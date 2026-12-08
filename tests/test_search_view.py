import sys
import types

import pytest

try:
    import yt_dlp  # noqa: F401
except ImportError:
    sys.modules["yt_dlp"] = types.ModuleType("yt_dlp")

from bot.services.sc_search import SearchType, TrackResult
from bot.services.search_view import (
    PAGE_SIZE,
    build_page_buttons,
    is_valid_page,
    make_callback,
    page_count,
    parse_callback,
    render_card,
    render_page,
)


def make_results(count):
    return [
        TrackResult(title=f"Трек {i}", artist=f"Артист {i}", url=f"https://soundcloud.com/a/{i}", duration=60 * i + 5)
        for i in range(1, count + 1)
    ]


# ---------- страницы ----------

@pytest.mark.parametrize("total, pages", [(0, 1), (1, 1), (5, 1), (6, 2), (10, 2), (11, 3)])
def test_page_count(total, pages):
    assert page_count(total) == pages


def test_is_valid_page():
    assert is_valid_page(0, 10) and is_valid_page(1, 10)
    assert not is_valid_page(2, 10)
    assert not is_valid_page(-1, 10)


def test_render_page_shows_title_artist_duration_and_numbers():
    text = render_page("кино", SearchType.ANY, make_results(7), 0)
    assert "«кино»" in text
    assert "страница 1 из 2" in text
    assert "1. Артист 1 — Трек 1 · 1:05" in text
    assert "5. Артист 5 — Трек 5 · 5:05" in text
    assert "6. Артист 6" not in text


def test_second_page_continues_numbering():
    text = render_page("кино", SearchType.ANY, make_results(7), 1)
    assert "страница 2 из 2" in text
    assert "6. Артист 6 — Трек 6" in text
    assert "7. Артист 7 — Трек 7" in text
    assert "1. Артист 1" not in text


def test_render_page_mentions_search_type():
    assert "по исполнителю" in render_page("кино", SearchType.ARTIST, make_results(1), 0)
    assert "по названию" in render_page("кино", SearchType.TRACK, make_results(1), 0)


def test_long_titles_are_shortened_but_duration_stays():
    long_track = TrackResult(title="Я" * 500, artist="А" * 500, url="https://soundcloud.com/a/b", duration=125)
    line = render_page("q", SearchType.ANY, [long_track], 0).splitlines()[3]
    assert len(line) <= 110
    assert line.endswith("· 2:05")


def test_out_of_range_page_is_clamped_when_rendering():
    assert "страница 2 из 2" in render_page("q", SearchType.ANY, make_results(7), 99)


# ---------- кнопки ----------

def test_single_page_has_only_number_buttons():
    rows = build_page_buttons("abcd1234", make_results(3), 0)
    assert len(rows) == 1
    assert [text for text, _ in rows[0]] == ["1", "2", "3"]


def test_number_buttons_point_to_correct_tracks():
    rows = build_page_buttons("abcd1234", make_results(8), 1)
    assert [text for text, _ in rows[0]] == ["6", "7", "8"]
    actions = [parse_callback(data) for _, data in rows[0]]
    assert [(a.action, a.value) for a in actions] == [("t", 5), ("t", 6), ("t", 7)]


def test_navigation_buttons_on_first_middle_and_last_pages():
    results = make_results(11)

    first = [text for text, _ in build_page_buttons("abcd1234", results, 0)[1]]
    middle = [text for text, _ in build_page_buttons("abcd1234", results, 1)[1]]
    last = [text for text, _ in build_page_buttons("abcd1234", results, 2)[1]]

    assert first == ["1/3", "Вперёд ▶"]
    assert middle == ["◀ Назад", "2/3", "Вперёд ▶"]
    assert last == ["◀ Назад", "3/3"]


def test_navigation_buttons_target_neighbouring_pages():
    rows = build_page_buttons("abcd1234", make_results(11), 1)
    back, indicator, forward = (parse_callback(data) for _, data in rows[1])
    assert (back.action, back.value) == ("p", 0)
    assert indicator.action == "n"
    assert (forward.action, forward.value) == ("p", 2)


def test_all_callback_data_fit_telegram_limit():
    session_id = "x" * 8
    rows = build_page_buttons(session_id, make_results(PAGE_SIZE * 3), 1)
    for row in rows:
        for _, data in row:
            assert len(data.encode()) <= 64


# ---------- карточка ----------

def test_card_has_title_artist_duration_link_and_position():
    track = make_results(1)[0]
    card = render_card(track, 2, 10)
    assert "Трек 1" in card and "Артист 1" in card and "1:05" in card
    assert "https://soundcloud.com/a/1" in card
    assert "Трек 3 из 10" in card


def test_card_without_duration_has_no_clock_line():
    track = TrackResult(title="T", artist="A", url="https://soundcloud.com/a/b")
    assert "⏱" not in render_card(track, 0, 1)


# ---------- разбор callback_data ----------

def test_parse_roundtrip():
    parsed = parse_callback(make_callback("Ab-_1234", "t", 7))
    assert (parsed.session_id, parsed.action, parsed.value) == ("Ab-_1234", "t", 7)


@pytest.mark.parametrize(
    "data",
    [
        None,
        "",
        "garbage",
        "play_AgAD",                  # кнопка другого формата
        "s|abcd1234",                 # нет действия
        "s|abcd1234|t",               # нет номера
        "s|abcd1234|t|",
        "s|abcd1234|t|-1",            # отрицательный номер
        "s|abcd1234|t|1.5",
        "s|abcd1234|t|²",             # цифра, которая ломает int()
        "s|abcd1234|t|1234567",       # слишком длинное число
        "s|abcd1234|t|1|extra",
        "s|abcd1234|x|1",             # неизвестное действие
        "s|abcd1234|d|1",             # действия, которых в этой версии нет
        "s|abcd1234|c",
        "s|abcd1234|n|1",             # лишний аргумент у кнопки без номера
        "s|ab|t|1",                   # слишком короткий идентификатор
        "s|ab cd 1234|t|1",           # недопустимые символы
        "x|abcd1234|t|1",
        "s|abcd1234|t|1" + "0" * 80,  # длиннее лимита Telegram
    ],
)
def test_parse_rejects_invalid_data(data):
    assert parse_callback(data) is None
