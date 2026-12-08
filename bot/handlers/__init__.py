import logging

from aiogram import Bot, F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from bot.services.help_text import (
    CANCEL_DONE_TEXT,
    CANCEL_NOTHING_TEXT,
    HELP_TEXT,
    UNKNOWN_COMMAND_TEXT,
)
from bot.services.link_validator import is_valid_soundcloud_url
from aiogram.types import FSInputFile

from bot.services.sc_downloader import (
    download_track,
    TrackDownloadUnavailableError,
    SoundCloudDownloadError,
)
from bot.services.sc_search import (
    EmptyQueryError,
    SearchServiceError,
    SearchType,
    search_tracks,
)
from bot.services.search_sessions import SearchSession, SearchSessionStore
from bot.services.search_view import (
    Button,
    build_page_buttons,
    is_valid_page,
    parse_callback,
    render_card,
    render_page,
)

logger = logging.getLogger(__name__)

router = Router()

# Результаты поиска, к которым привязаны кнопки в чате
sessions = SearchSessionStore()

EMPTY_QUERY_TEXT = (
    "Введи название трека или имя исполнителя.\n"
    "Например: Кино Группа крови или /artist Кино"
)
STALE_TEXT = "Результаты устарели. Отправь запрос заново."


def _markup(rows: list[list[Button]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
            for row in rows
        ]
    )


@router.message(CommandStart())
async def start_handler(message: types.Message):
    await message.answer(
        "Привет! Я SoundCloud Бот для скачивания музыки! 🎵\n\n"
        "Отправь мне ссылку на композицию SoundCloud, "
        "и я попробую получить информацию о ней.\n\n"
        "Или напиши название трека — я покажу найденные варианты.\n"
        "Поиск по названию: /track название\n"
        "Поиск по исполнителю: /artist имя\n\n"
        "Все возможности и команды: /help"
    )


@router.message(Command("help"))
async def help_handler(message: types.Message):
    await message.answer(HELP_TEXT)


@router.message(Command("cancel"))
async def cancel_handler(message: types.Message):
    # Сбрасываем активные результаты поиска пользователя; старые кнопки станут «устаревшими»
    user = message.from_user
    cancelled = sessions.cancel_for_owner(user.id) if user is not None else 0
    await message.answer(CANCEL_DONE_TEXT if cancelled else CANCEL_NOTHING_TEXT)


@router.message(Command("track"))
async def track_search_handler(message: types.Message, command: CommandObject):
    await run_search(message, command.args or "", SearchType.TRACK)


@router.message(Command("artist"))
async def artist_search_handler(message: types.Message, command: CommandObject):
    await run_search(message, command.args or "", SearchType.ARTIST)


async def run_search(message: types.Message, query: str, search_type: SearchType) -> None:
    if not query.strip():
        await message.answer(EMPTY_QUERY_TEXT)
        return

    status = await message.answer("Ищу по названию...🔎 ")

    try:
        results = await search_tracks(query, search_type)
    except EmptyQueryError:
        await status.edit_text(EMPTY_QUERY_TEXT)
        return
    except SearchServiceError:
        logger.exception("Поиск не удался: %r", query)
        await status.edit_text("Не удалось выполнить поиск. Попробуй ещё раз чуть позже.")
        return

    if not results:
        await status.edit_text(
            f"По запросу «{query.strip()[:60]}» ничего не найдено.\n"
            "Попробуй изменить запрос."
        )
        return

    session_id = sessions.create(message.from_user.id, query.strip(), search_type, results)
    await status.edit_text(
        render_page(query.strip(), search_type, results, 0),
        reply_markup=_markup(build_page_buttons(session_id, results, 0)),
    )


# ---------- кнопки под результатами ----------

@router.callback_query(F.data.startswith("s|"))
async def search_callback_handler(callback: CallbackQuery, bot: Bot):
    action = parse_callback(callback.data)
    session = sessions.get(action.session_id) if action else None

    if action is None or session is None:
        await _answer_stale(callback)
        return

    if callback.from_user.id != session.owner_id:
        await callback.answer("Это результаты другого пользователя.", show_alert=True)
        return

    message = _message_of(callback)
    if message is None:
        await _answer_stale(callback)
        return

    total = len(session.results)

    if action.action == "n":
        await callback.answer()

    elif action.action == "p":
        if not is_valid_page(action.value, total):
            await callback.answer("Такой страницы нет.", show_alert=True)
            return
        await _show_page(message, session, action.session_id, action.value)
        await callback.answer()

    elif action.action == "t":
        if action.value >= total:
            await callback.answer("Такого трека нет в результатах.", show_alert=True)
            return
        await callback.answer()
        await _send_card(bot, message.chat.id, session, action.value)


async def _show_page(message: types.Message, session: SearchSession, session_id: str, page: int) -> None:
    try:
        await message.edit_text(
            render_page(session.query, session.search_type, session.results, page),
            reply_markup=_markup(build_page_buttons(session_id, session.results, page)),
        )
    except TelegramBadRequest:
        pass  # например, «message is not modified» при повторном нажатии


async def _send_card(bot: Bot, chat_id: int, session: SearchSession, index: int) -> None:
    track = session.results[index]
    text = render_card(track, index, len(session.results))

    if track.cover_url:
        try:
            await bot.send_photo(chat_id, photo=track.cover_url, caption=text)
            return
        except TelegramBadRequest:
            logger.info("Не удалось отправить обложку %s, показываю карточку без неё", track.cover_url)

    await bot.send_message(chat_id, text)


async def _answer_stale(callback: CallbackQuery) -> None:
    await callback.answer(STALE_TEXT, show_alert=True)
    message = _message_of(callback)
    if message is not None:
        try:
            await message.edit_reply_markup(reply_markup=None)  # убираем «мёртвые» кнопки
        except TelegramBadRequest:
            pass


def _message_of(callback: CallbackQuery) -> types.Message | None:
    message = callback.message
    return message if isinstance(message, types.Message) else None


@router.message()
async def message_handler(message: types.Message):
    if not message.text:
        await message.answer("Пожалуйста, отправь текстовое сообщение.")
        return

    text = message.text.strip()

    if text.startswith("/"):
        await message.answer(UNKNOWN_COMMAND_TEXT)
        return

    # Не ссылка — значит, это поисковый запрос
    if not text.lower().startswith(("http://", "https://")):
        await run_search(message, text, SearchType.ANY)
        return

    if not is_valid_soundcloud_url(text):
        await message.answer(
            "Некорректная ссылка. Отправь ссылку на отдельный трек SoundCloud "
            "в формате https://soundcloud.com/исполнитель/название-трека."
        )
        return

    await message.answer("Получаю аудиофайл... 🎶")

    audio = None

    try:
        audio = await download_track(text)

        await message.answer_audio(
            audio=FSInputFile(audio.path),
            title=audio.title,
            performer=audio.artist,
            thumbnail=(
                FSInputFile(audio.thumbnail_path)
                if audio.thumbnail_path is not None
                else None
            ),
        )
    except TrackDownloadUnavailableError as exc:
        await message.answer(str(exc))

    except SoundCloudDownloadError as exc:
        await message.answer(str(exc))

    except Exception:
        logger.exception("Непредвиденная ошибка при обработке ссылки SoundCloud")
        await message.answer(
            "Произошла непредвиденная ошибка при обработке трека. "
            "Попробуй позже или отправь другую ссылку."
        )

    finally:
        if audio is not None:
            audio.cleanup()


@router.error()
async def unexpected_error_handler(event: types.ErrorEvent):
    """Last-resort handler for unexpected errors in other bot handlers."""
    logger.exception(
        "Непредвиденная ошибка при обработке обновления",
        exc_info=event.exception,
    )
    message = getattr(event.update, "message", None)
    if message is not None:
        try:
            await message.answer(
                "Произошла непредвиденная ошибка. Попробуй выполнить команду позже."
            )
        except Exception:
            logger.exception("Не удалось отправить сообщение об ошибке пользователю")
    return True
