import hashlib
import logging
import os
from collections import OrderedDict

from aiogram import Bot, F, Router, types
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    ChosenInlineResult,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InlineQueryResultCachedAudio,
    InputMediaAudio,
    InputTextMessageContent,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from bot.services.link_validator import is_valid_soundcloud_url
from bot.services.messages import human_error, safe_filename, track_button_label
from bot.services.pick_cache import PickCache
from bot.services.soundcloud.client import SoundCloudClient
from bot.services.soundcloud.models import TrackInfo

logger = logging.getLogger(__name__)

router = Router()
client = SoundCloudClient()

SEARCH_LIMIT = 5   # сколько вариантов показываем в личке
INLINE_LIMIT = 3   # в inline-режиме Telegram ждёт ответ недолго, поэтому меньше
HISTORY_LIMIT = 10

FILE_ID_CACHE_SIZE = 1000

user_history: dict[int, list[dict]] = {}
search_cache = PickCache()
_busy: set[tuple[int, str]] = set()  # (user_id, url): защита от повторных нажатий в личке
_inline_jobs: set[str] = set()       # inline_message_id, которые прямо сейчас обрабатываются

# url трека -> file_id уже загруженного аудио. Повторная отправка того же трека мгновенная.
file_id_cache: OrderedDict[str, str] = OrderedDict()

HELP_TEXT = (
    "1. Напиши название трека — я покажу несколько вариантов, выбери нужный.\n"
    "2. Или отправь ссылку на трек SoundCloud.\n"
    "3. В любом чате: @scdwlndbot название"
)


# ---------- вспомогательное ----------

def _short_id(file_id: str) -> str:
    """file_id длиннее лимита callback_data (64 байта), поэтому в кнопку идёт хэш."""
    return hashlib.sha1(file_id.encode()).hexdigest()[:10]


def _remember(user_id: int, title: str, file_id: str) -> None:
    history = user_history.setdefault(user_id, [])
    history.append({"title": title, "file_id": file_id})
    del history[:-HISTORY_LIMIT]


def _unique_recent(history: list[dict], limit: int) -> list[dict]:
    seen: set[str] = set()
    result = []
    for item in reversed(history):
        if item["file_id"] in seen:
            continue
        seen.add(item["file_id"])
        result.append(item)
    return result[:limit]


def _download_keyboard(token: str, index: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬇️ Скачать", callback_data=f"dl|{token}|{index}")]]
    )


def _parse_pick(data: str) -> tuple[list[TrackInfo], int] | None:
    """'pick|токен|номер' или 'dl|токен|номер' -> (треки, номер). None, если кэш устарел."""
    try:
        _, token, raw_index = data.split("|")
        index = int(raw_index)
    except ValueError:
        return None
    tracks = search_cache.get(token)
    if not tracks or not 0 <= index < len(tracks):
        return None
    return tracks, index


async def _safe_delete(message: types.Message) -> None:
    try:
        await message.delete()
    except TelegramBadRequest:
        pass


def _cache_file_id(url: str, file_id: str) -> None:
    file_id_cache[url] = file_id
    file_id_cache.move_to_end(url)
    while len(file_id_cache) > FILE_ID_CACHE_SIZE:
        file_id_cache.popitem(last=False)


def _audio_caption(track: TrackInfo) -> str:
    return f"🎵 {track.title}\n👤 {track.artist}"


def _storage_chat_id(fallback_user_id: int) -> int:
    """Куда бот временно загружает аудио, чтобы получить file_id для inline-режима.

    STORAGE_CHAT_ID в .env — числовой Telegram ID владельца (или приватного канала).
    Если не задан, используется тот, кто нажал кнопку: ему нужно хотя бы раз нажать Start у бота.
    """
    raw = os.getenv("STORAGE_CHAT_ID", "").strip()
    if raw.lstrip("-").isdigit():
        return int(raw)
    return fallback_user_id


async def _upload_audio(bot: Bot, chat_id: int, track: TrackInfo, *, silent: bool = False) -> types.Message:
    """Скачивает трек и отправляет в указанный чат. Ошибки пробрасываются вызывающему."""
    client.check_limits(track)
    downloaded = await client.download_audio(track.url)
    try:
        info = downloaded.info
        return await bot.send_audio(
            chat_id=chat_id,
            audio=FSInputFile(downloaded.path, filename=safe_filename(info)),
            title=info.title,
            performer=info.artist,
            duration=info.duration,
            caption=_audio_caption(info),
            disable_notification=silent,
        )
    finally:
        downloaded.cleanup()


async def deliver_track(bot: Bot, chat_id: int, user_id: int, track: TrackInfo) -> None:
    """Отправляет трек в чат (в личке с ботом). Ошибки пробрасываются вызывающему."""
    cached = file_id_cache.get(track.url)
    if cached:
        try:
            await bot.send_audio(chat_id=chat_id, audio=cached, caption=_audio_caption(track))
            _remember(user_id, track.title, cached)
            return
        except TelegramBadRequest:
            file_id_cache.pop(track.url, None)  # file_id мог устареть — скачиваем заново

    sent = await _upload_audio(bot, chat_id, track)
    if sent.audio:
        _cache_file_id(track.url, sent.audio.file_id)
        _remember(user_id, track.title, sent.audio.file_id)


# ---------- команды и история ----------

@router.message(CommandStart())
async def start_handler(message: types.Message):
    user_id = message.from_user.id
    history = _unique_recent(user_history.get(user_id, []), limit=5)

    keyboard = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🔍 Как искать?")]],
        resize_keyboard=True,
        input_field_placeholder="Введите название трека или ссылку...",
    )

    if not history:
        await message.answer(
            "Привет! Я SoundCloud Бот! 🎵\n\n"
            "Напиши название трека — я покажу варианты, а ты выберешь нужный. "
            "Или пришли ссылку на трек.",
            reply_markup=keyboard,
        )
        return

    inline_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=item["title"][:60], callback_data=f"play|{_short_id(item['file_id'])}")]
            for item in history
        ]
    )
    await message.answer("Твои последние треки:", reply_markup=inline_kb)
    await message.answer("Или отправь новое название.", reply_markup=keyboard)


@router.message(Command("help"))
@router.message(F.text == "🔍 Как искать?")
async def help_search_handler(message: types.Message):
    await message.answer(HELP_TEXT)


@router.callback_query(F.data.startswith("play|"))
async def play_from_history(callback: CallbackQuery, bot: Bot):
    short = callback.data.split("|", 1)[1]
    for item in user_history.get(callback.from_user.id, []):
        if _short_id(item["file_id"]) == short:
            await callback.answer()
            await bot.send_audio(chat_id=callback.message.chat.id, audio=item["file_id"])
            return
    await callback.answer("Список устарел — отправь /start ещё раз.", show_alert=True)


# ---------- поиск в личке ----------

@router.message(F.text, ~F.text.startswith("/"))
async def message_handler(message: types.Message, bot: Bot):
    text = message.text.strip()
    if not text:
        return

    if text.lower().startswith(("http://", "https://")):
        await handle_link(message, bot, text)
    else:
        await handle_search(message, text)


async def handle_link(message: types.Message, bot: Bot, url: str):
    if not is_valid_soundcloud_url(url):
        await message.answer(
            "🤔 Это не похоже на ссылку на отдельный трек SoundCloud.\n"
            "Нужен формат: https://soundcloud.com/исполнитель/название-трека"
        )
        return

    status = await message.answer("⏳ Скачиваю трек...")
    user_id = message.from_user.id
    try:
        track = await client.resolve(url)
        await deliver_track(bot, message.chat.id, user_id, track)
    except Exception as exc:
        logger.exception("Не удалось скачать по ссылке %s", url)
        await status.edit_text(human_error(exc))
        return
    await _safe_delete(status)


async def handle_search(message: types.Message, query: str):
    status = await message.answer("🔎 Ищу...")
    try:
        tracks = await client.search_multiple(query, limit=SEARCH_LIMIT)
    except Exception as exc:
        logger.exception("Поиск не удался: %r", query)
        await status.edit_text(human_error(exc))
        return

    if not tracks:
        await status.edit_text(
            f"😕 По запросу «{query}» ничего не нашлось.\n"
            "Попробуй написать иначе, например: исполнитель + название."
        )
        return

    token = search_cache.put(tracks)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=track_button_label(track), callback_data=f"pick|{token}|{i}")]
            for i, track in enumerate(tracks)
        ]
    )
    await status.edit_text("Вот что нашлось — выбери трек:", reply_markup=keyboard)


@router.callback_query(F.data.startswith("pick|"))
async def pick_handler(callback: CallbackQuery, bot: Bot):
    picked = _parse_pick(callback.data)
    if picked is None:
        await callback.answer("Результаты устарели — поищи ещё раз.", show_alert=True)
        return
    tracks, index = picked
    track = tracks[index]

    user_id = callback.from_user.id
    chat_id = callback.message.chat.id
    key = (user_id, track.url)
    if key in _busy:
        await callback.answer("Этот трек уже скачивается ⏳")
        return

    await callback.answer("⏳ Скачиваю...")
    status = await bot.send_message(chat_id, f"⏳ Скачиваю: {track.display_name}")
    _busy.add(key)
    try:
        await deliver_track(bot, chat_id, user_id, track)
    except Exception as exc:
        logger.exception("Не удалось скачать %s", track.url)
        await status.edit_text(human_error(exc))
        return
    finally:
        _busy.discard(key)
    await _safe_delete(status)


# ---------- inline-режим ----------
#
# Схема: в чат получателя уходит сообщение-заготовка. Бот скачивает трек, загружает его
# во временный чат (STORAGE_CHAT_ID или чат нажавшего), получает file_id и подменяет заготовку
# на аудио через editMessageMedia. Для inline-сообщений Telegram разрешает только file_id/URL,
# загрузить файл напрямую нельзя — поэтому и нужен промежуточный чат.

@router.inline_query()
async def inline_search_handler(inline_query: InlineQuery):
    query_text = inline_query.query.strip()
    user_id = inline_query.from_user.id

    # Пустой запрос: показываем историю (без скачивания)
    if not query_text:
        history = _unique_recent(user_history.get(user_id, []), limit=10)
        results = [
            InlineQueryResultCachedAudio(id=_short_id(item["file_id"]), audio_file_id=item["file_id"])
            for item in history
        ]
        await inline_query.answer(results, cache_time=1, is_personal=True)
        return

    # Не ищем на каждую первую букву: поиск небыстрый
    if len(query_text) < 3:
        await inline_query.answer([], cache_time=1)
        return

    try:
        tracks = await client.search_multiple(query_text, limit=INLINE_LIMIT)
    except Exception:
        logger.exception("Inline-поиск не удался: %r", query_text)
        await inline_query.answer([], cache_time=1)
        return

    token = search_cache.put(tracks)
    results = []
    for i, track in enumerate(tracks):
        cached = file_id_cache.get(track.url)
        if cached:
            # Трек уже загружали: он отправится в чат сразу как аудио, без ожидания
            results.append(InlineQueryResultCachedAudio(id=_short_id(cached), audio_file_id=cached))
            continue

        details = f"👤 {track.artist}"
        if track.duration_str:
            details += f" · {track.duration_str}"
        results.append(
            InlineQueryResultArticle(
                # result_id вернётся в chosen_inline_result: по нему найдём трек
                id=f"{token}:{i}",
                title=track.title,
                description=details,
                thumbnail_url=track.artwork_url,
                input_message_content=InputTextMessageContent(
                    message_text=(
                        f"🎵 {track.display_name}\n\n"
                        "⏳ Загружаю трек… Если он не появился за несколько секунд — нажми кнопку ниже."
                    )
                ),
                reply_markup=_download_keyboard(token, i),
            )
        )
    await inline_query.answer(results, cache_time=30)


async def _edit_inline_text(bot: Bot, inline_message_id: str, text: str, keyboard=None) -> None:
    try:
        await bot.edit_message_text(text=text, inline_message_id=inline_message_id, reply_markup=keyboard)
    except TelegramBadRequest:
        pass


async def _delete_message(bot: Bot, chat_id: int, message_id: int) -> None:
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except (TelegramBadRequest, TelegramForbiddenError):
        pass


async def _attach_audio_to_inline(bot: Bot, inline_message_id: str, storage_chat_id: int, track: TrackInfo) -> str:
    """Превращает inline-сообщение в аудио. Возвращает file_id."""
    for _attempt in (1, 2):
        file_id = file_id_cache.get(track.url)
        from_cache = file_id is not None
        storage_message_id = None

        if not from_cache:
            sent = await _upload_audio(bot, storage_chat_id, track, silent=True)
            file_id = sent.audio.file_id
            storage_message_id = sent.message_id
            _cache_file_id(track.url, file_id)

        try:
            await bot.edit_message_media(
                inline_message_id=inline_message_id,
                media=InputMediaAudio(
                    media=file_id,
                    caption=_audio_caption(track),
                    title=track.title,
                    performer=track.artist,
                    duration=track.duration,
                ),
            )
            return file_id
        except TelegramBadRequest:
            if not from_cache:
                raise
            # file_id из кэша мог устареть — убираем его и повторяем с загрузкой заново
            file_id_cache.pop(track.url, None)
        finally:
            # Временную копию в служебном чате убираем, чтобы не засорять переписку
            if storage_message_id is not None:
                await _delete_message(bot, storage_chat_id, storage_message_id)


async def process_inline_track(
    bot: Bot, inline_message_id: str, user_id: int, track: TrackInfo, token: str, index: int
) -> None:
    # Сюда можно попасть двумя путями (автозапуск после выбора и кнопка) — обрабатываем один раз
    if inline_message_id in _inline_jobs:
        return
    _inline_jobs.add(inline_message_id)
    try:
        file_id = await _attach_audio_to_inline(bot, inline_message_id, _storage_chat_id(user_id), track)
        _remember(user_id, track.title, file_id)
    except TelegramForbiddenError:
        await _edit_inline_text(
            bot,
            inline_message_id,
            "⚠️ Не могу загрузить трек: сначала открой бота в личных сообщениях и нажми Start, "
            "потом нажми «Скачать».",
            _download_keyboard(token, index),
        )
    except Exception as exc:
        logger.exception("Не удалось отправить %s через inline", track.url)
        await _edit_inline_text(bot, inline_message_id, human_error(exc), _download_keyboard(token, index))
    finally:
        _inline_jobs.discard(inline_message_id)


@router.chosen_inline_result()
async def inline_result_chosen(chosen: ChosenInlineResult, bot: Bot):
    """Срабатывает сразу после выбора результата (нужен /setinlinefeedback в BotFather)."""
    if not chosen.inline_message_id or ":" not in chosen.result_id:
        return  # готовое аудио из кэша/истории: в нём уже всё есть
    token, _, raw_index = chosen.result_id.partition(":")
    try:
        index = int(raw_index)
    except ValueError:
        return
    tracks = search_cache.get(token)
    if not tracks or not 0 <= index < len(tracks):
        return
    await process_inline_track(bot, chosen.inline_message_id, chosen.from_user.id, tracks[index], token, index)


@router.callback_query(F.data.startswith("dl|"))
async def download_from_inline(callback: CallbackQuery, bot: Bot):
    """Запасной путь: кнопка «Скачать» в сообщении (если автозапуск не включён)."""
    picked = _parse_pick(callback.data)
    if picked is None:
        await callback.answer("Результаты устарели — поищи заново.", show_alert=True)
        return
    if not callback.inline_message_id:
        await callback.answer("Эта кнопка работает только в inline-режиме.", show_alert=True)
        return
    if callback.inline_message_id in _inline_jobs:
        await callback.answer("Уже загружаю ⏳")
        return

    tracks, index = picked
    token = callback.data.split("|")[1]
    await callback.answer("⏳ Загружаю трек...")
    await process_inline_track(
        bot, callback.inline_message_id, callback.from_user.id, tracks[index], token, index
    )
