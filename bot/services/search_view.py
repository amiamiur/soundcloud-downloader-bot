"""Как выглядят результаты поиска в Telegram (задание #14).

Здесь нет зависимостей от aiogram: функции возвращают текст и описание кнопок в виде
пар (подпись, callback_data), а обработчики превращают их в настоящую клавиатуру.

Формат callback_data (не длиннее 64 байт):
    s|<сессия>|p|<страница>   перейти на страницу (с нуля)
    s|<сессия>|t|<номер>      открыть карточку трека (номер с нуля)
    s|<сессия>|n              «пустая» кнопка с номером страницы
"""

import re
from dataclasses import dataclass

from bot.services.sc_search import SearchType, TrackResult

PAGE_SIZE = 5

Button = tuple[str, str]  # (подпись, callback_data)

_SEARCH_TYPE_LABELS = {
    SearchType.ANY: "",
    SearchType.TRACK: " (по названию)",
    SearchType.ARTIST: " (по исполнителю)",
}

_SESSION_ID = re.compile(r"[A-Za-z0-9_-]{4,16}")
_NUMBER = re.compile(r"[0-9]{1,6}")
_VALUE_ACTIONS = {"p", "t"}
_PLAIN_ACTIONS = {"n"}


# ---------- страницы ----------

def page_count(total: int) -> int:
    return max(1, -(-total // PAGE_SIZE))


def is_valid_page(page: int, total: int) -> bool:
    return 0 <= page < page_count(total)


def render_page(query: str, search_type: SearchType, results: list[TrackResult], page: int) -> str:
    pages = page_count(len(results))
    page = min(max(page, 0), pages - 1)
    start = page * PAGE_SIZE

    lines = [
        f"🔎 «{_shorten(query, 60)}»{_SEARCH_TYPE_LABELS[search_type]}",
        f"Найдено: {len(results)} · страница {page + 1} из {pages}",
        "",
    ]
    for number, track in enumerate(results[start:start + PAGE_SIZE], start=start + 1):
        suffix = f" · {track.duration_text}" if track.duration_text else ""
        name = _shorten(f"{number}. {track.artist} — {track.title}", 110 - len(suffix))
        lines.append(name + suffix)
    lines += ["", "Выберите номер трека:"]
    return "\n".join(lines)


def build_page_buttons(session_id: str, results: list[TrackResult], page: int) -> list[list[Button]]:
    pages = page_count(len(results))
    page = min(max(page, 0), pages - 1)
    start = page * PAGE_SIZE

    numbers = [
        (str(index + 1), make_callback(session_id, "t", index))
        for index in range(start, min(start + PAGE_SIZE, len(results)))
    ]
    rows = [numbers]

    if pages > 1:
        nav: list[Button] = []
        if page > 0:
            nav.append(("◀ Назад", make_callback(session_id, "p", page - 1)))
        nav.append((f"{page + 1}/{pages}", make_callback(session_id, "n")))
        if page < pages - 1:
            nav.append(("Вперёд ▶", make_callback(session_id, "p", page + 1)))
        rows.append(nav)
    return rows


# ---------- карточка трека ----------

def render_card(track: TrackResult, index: int, total: int) -> str:
    lines = [f"🎵 {_shorten(track.title, 300)}", f"👤 {_shorten(track.artist, 200)}"]
    if track.duration_text:
        lines.append(f"⏱ {track.duration_text}")
    lines += [f"🔗 {track.url}", "", f"Трек {index + 1} из {total}"]
    return "\n".join(lines)


# ---------- callback_data ----------

def make_callback(session_id: str, action: str, value: int | None = None) -> str:
    parts = ["s", session_id, action]
    if value is not None:
        parts.append(str(value))
    return "|".join(parts)


@dataclass(frozen=True)
class CallbackAction:
    session_id: str
    action: str
    value: int | None


def parse_callback(data: str | None) -> CallbackAction | None:
    """Разбирает callback_data. Всё, что не похоже на наши кнопки, даёт None."""
    if not isinstance(data, str) or not data or len(data.encode()) > 64:
        return None

    parts = data.split("|")
    if len(parts) < 3 or parts[0] != "s" or not _SESSION_ID.fullmatch(parts[1]):
        return None

    session_id, action = parts[1], parts[2]
    if action in _PLAIN_ACTIONS and len(parts) == 3:
        return CallbackAction(session_id, action, None)
    if action in _VALUE_ACTIONS and len(parts) == 4 and _NUMBER.fullmatch(parts[3]):
        return CallbackAction(session_id, action, int(parts[3]))
    return None


def _shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 1)].rstrip() + "…"
