"""Поиск музыкальных композиций SoundCloud (задание #13).

Поиск идёт через yt-dlp (`scsearch`): тот же инструмент, что скачивает аудио, никаких
дополнительных ключей не нужно. yt-dlp умеет только общий поиск по трекам, поэтому режимы
«по названию» и «по исполнителю» реализованы фильтрацией выдачи SoundCloud:

* SearchType.ANY    — как поиск на сайте: совпадение по названию или по исполнителю;
* SearchType.TRACK  — слова запроса должны встречаться в названии трека;
* SearchType.ARTIST — слова запроса должны встречаться в имени исполнителя.

Если ничего не найдено, возвращается пустой список (это не ошибка). Пустой запрос и сбой
сервиса — отдельные исключения, чтобы Telegram-обработчик мог показать понятный текст.
"""

import asyncio
import re
from dataclasses import dataclass
from enum import Enum

import yt_dlp

SEARCH_RESULTS_LIMIT = 10  # сколько результатов запрашиваем у SoundCloud
MAX_QUERY_LENGTH = 200
_MAX_LIMIT = 50

_UNKNOWN_TITLE = "Без названия"
_UNKNOWN_ARTIST = "Неизвестный исполнитель"

# Миниатюры SoundCloud отличаются суффиксом перед расширением (-large, -original, ...).
# Для Telegram берём 500x500: достаточно крупно и точно меньше лимита на размер фото.
_ARTWORK_SUFFIX = re.compile(r"-(?:original|large|crop|badge|small|tiny|mini|t\d+x\d+)(\.\w+)$")


class SearchType(str, Enum):
    ANY = "any"
    TRACK = "track"
    ARTIST = "artist"


class SearchError(Exception):
    """Базовая ошибка поиска."""


class EmptyQueryError(SearchError):
    """Поисковый запрос пустой."""


class SearchServiceError(SearchError):
    """SoundCloud или сеть не ответили."""


def format_duration(seconds: int | None) -> str:
    """65 -> '1:05', 3725 -> '1:02:05'. Если длительность неизвестна — пустая строка."""
    if not seconds:
        return ""
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


@dataclass(frozen=True)
class TrackResult:
    """Найденная композиция в виде, удобном для Telegram-обработчика."""

    title: str
    artist: str
    url: str
    duration: int | None = None  # секунды
    cover_url: str | None = None

    @property
    def duration_text(self) -> str:
        return format_duration(self.duration)

    @property
    def display_name(self) -> str:
        return f"{self.artist} — {self.title}"


async def search_tracks(
    query: str,
    search_type: SearchType = SearchType.ANY,
    limit: int = SEARCH_RESULTS_LIMIT,
) -> list[TrackResult]:
    """Ищет композиции. Для режимов TRACK и ARTIST результатов может быть меньше `limit`."""
    clean_query = _clean_query(query)
    if not clean_query:
        raise EmptyQueryError("Пустой поисковый запрос")

    limit = max(1, min(int(limit), _MAX_LIMIT))

    try:
        info = await asyncio.to_thread(_search_sync, clean_query, limit)
    except Exception as exc:
        raise SearchServiceError("Не удалось выполнить поиск на SoundCloud") from exc

    return _collect_results(info, clean_query, SearchType(search_type), limit)


def _clean_query(query: object) -> str:
    """Схлопывает пробелы и переводы строк, обрезает слишком длинный запрос."""
    if not isinstance(query, str):
        return ""
    return " ".join(query.split())[:MAX_QUERY_LENGTH].strip()


def _search_sync(query: str, limit: int):
    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "socket_timeout": 20,
    }
    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(f"scsearch{limit}:{query}", download=False)


def _collect_results(info, query: str, search_type: SearchType, limit: int) -> list[TrackResult]:
    entries = (info or {}).get("entries") or []
    tokens = _normalize(query).split()

    results: list[TrackResult] = []
    seen_urls: set[str] = set()

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        result = _entry_to_result(entry)
        if result is None or result.url in seen_urls:
            continue
        if not _passes_filter(entry, result, tokens, search_type):
            continue
        seen_urls.add(result.url)
        results.append(result)
        if len(results) >= limit:
            break

    return results


def _entry_to_result(entry: dict) -> TrackResult | None:
    url = _as_text(entry.get("webpage_url")) or _as_text(entry.get("url"))
    if not url.startswith(("http://", "https://")):
        return None

    return TrackResult(
        title=_as_text(entry.get("title")) or _UNKNOWN_TITLE,
        artist=_artist_names(entry) or _UNKNOWN_ARTIST,
        url=url,
        duration=_duration(entry.get("duration")),
        cover_url=_cover_url(entry),
    )


def _artist_names(entry: dict) -> str:
    for key in ("uploader", "artist", "channel"):
        value = _as_text(entry.get(key))
        if value:
            return value
    return ""


def _passes_filter(entry: dict, result: TrackResult, tokens: list[str], search_type: SearchType) -> bool:
    if search_type is SearchType.TRACK:
        return _contains_all(result.title, tokens)
    if search_type is SearchType.ARTIST:
        names = " ".join(
            _as_text(entry.get(key)) for key in ("uploader", "artist", "channel")
        )
        return _contains_all(names, tokens)
    return True


def _contains_all(text: str, tokens: list[str]) -> bool:
    """Все слова запроса есть в тексте. Пробелы игнорируются: «lil peep» найдёт «lilpeep»."""
    haystack = _normalize(text)
    squashed = haystack.replace(" ", "")
    return all(token in haystack or token in squashed for token in tokens)


def _normalize(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.casefold()).strip()


def _as_text(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return ", ".join(item.strip() for item in value if isinstance(item, str) and item.strip())
    return ""


def _duration(value: object) -> int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return int(value)
    return None


def _cover_url(entry: dict) -> str | None:
    thumbnail = _as_text(entry.get("thumbnail"))
    if not thumbnail:
        for item in reversed(entry.get("thumbnails") or []):
            if isinstance(item, dict) and _as_text(item.get("url")):
                thumbnail = _as_text(item["url"])
                break
    if not thumbnail.startswith(("http://", "https://")):
        return None
    return _ARTWORK_SUFFIX.sub(r"-t500x500\1", thumbnail)
