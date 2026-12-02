"""Тексты для пользователя. Здесь нет зависимостей от aiogram — легко тестировать."""
import re

from bot.services.soundcloud.errors import (
    FfmpegNotFound,
    SoundCloudError,
    TrackNotFound,
    TrackPrivate,
    TrackTooLong,
)
from bot.services.soundcloud.models import TrackInfo


def human_error(exc: Exception) -> str:
    """Понятное пользователю сообщение. Технические детали сюда не попадают — они в логах."""
    if isinstance(exc, TrackNotFound):
        return "❌ Трек не найден. Проверь ссылку или попробуй другое название."
    if isinstance(exc, TrackPrivate):
        return "🔒 Трек приватный или недоступен в этом регионе."
    if isinstance(exc, TrackTooLong):
        return "⚠️ Трек слишком длинный: Telegram не принимает аудио больше 50 МБ."
    if isinstance(exc, FfmpegNotFound):
        return "⚠️ Сервис сейчас не может обработать аудио. Администратор уже в курсе."
    if isinstance(exc, SoundCloudError):
        return "⚠️ SoundCloud сейчас не отвечает. Попробуй ещё раз чуть позже."
    return "⚠️ Что-то пошло не так. Попробуй ещё раз."


def track_button_label(track: TrackInfo, max_len: int = 58) -> str:
    """«Исполнитель — Название · 3:45», обрезанное так, чтобы длительность осталась видна."""
    suffix = f" · {track.duration_str}" if track.duration_str else ""
    name = track.display_name
    room = max_len - len(suffix)
    if len(name) > room:
        name = name[: max(room - 1, 1)].rstrip() + "…"
    return name + suffix


def safe_filename(track: TrackInfo) -> str:
    """Имя файла без символов, запрещённых в Windows/Linux."""
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", f"{track.artist} - {track.title}").strip(" .")
    return (base[:100] or "track") + ".mp3"
