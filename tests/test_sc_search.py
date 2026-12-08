import asyncio
import sys
import types

import pytest

# Тесты не ходят в SoundCloud. Если yt-dlp не установлен, подставляем пустую заглушку,
# а сам YoutubeDL в тестах всё равно заменяется на FakeYDL.
try:
    import yt_dlp  # noqa: F401
except ImportError:
    sys.modules["yt_dlp"] = types.ModuleType("yt_dlp")

from bot.services import sc_search
from bot.services.sc_search import (
    EmptyQueryError,
    SearchServiceError,
    SearchType,
    TrackResult,
    format_duration,
    search_tracks,
)


class FakeYDL:
    """Минимальная замена yt_dlp.YoutubeDL: запоминает запросы и отдаёт заготовленный ответ."""

    info = None
    error = None
    targets: list = []

    def __init__(self, options):
        self.options = options

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def extract_info(self, target, download=False):
        FakeYDL.targets.append((target, download))
        if FakeYDL.error:
            raise FakeYDL.error
        return FakeYDL.info


@pytest.fixture
def ydl(monkeypatch):
    FakeYDL.info = None
    FakeYDL.error = None
    FakeYDL.targets = []
    monkeypatch.setattr(sc_search.yt_dlp, "YoutubeDL", FakeYDL, raising=False)
    return FakeYDL


def entry(title="Song", uploader="Artist", url="https://soundcloud.com/artist/song", duration=200, **extra):
    return {"title": title, "uploader": uploader, "webpage_url": url, "duration": duration, **extra}


def run(query, search_type=SearchType.ANY, **kwargs):
    return asyncio.run(search_tracks(query, search_type, **kwargs))


# ---------- основная информация о треке ----------

def test_result_contains_title_artist_duration_url_cover(ydl):
    ydl.info = {
        "entries": [
            entry(
                "Группа крови",
                "Кино",
                "https://soundcloud.com/kino/gruppa-krovi",
                283.4,
                thumbnail="https://i1.sndcdn.com/artworks-abc-large.jpg",
            )
        ]
    }
    [track] = run("кино")

    assert track == TrackResult(
        title="Группа крови",
        artist="Кино",
        url="https://soundcloud.com/kino/gruppa-krovi",
        duration=283,
        cover_url="https://i1.sndcdn.com/artworks-abc-t500x500.jpg",
    )
    assert track.duration_text == "4:43"
    assert track.display_name == "Кино — Группа крови"


def test_cover_taken_from_thumbnails_list_when_no_thumbnail(ydl):
    ydl.info = {
        "entries": [
            entry(thumbnails=[{"url": "https://i1.sndcdn.com/a-small.jpg"}, {"url": "https://i1.sndcdn.com/a-original.png"}])
        ]
    }
    assert run("song")[0].cover_url == "https://i1.sndcdn.com/a-t500x500.png"


def test_missing_cover_and_duration_are_none(ydl):
    ydl.info = {"entries": [entry(duration=None)]}
    [track] = run("song")
    assert track.cover_url is None
    assert track.duration is None
    assert track.duration_text == ""


def test_missing_title_and_artist_get_placeholders(ydl):
    ydl.info = {"entries": [entry(title=None, uploader=None)]}
    [track] = run("song")
    assert track.title == "Без названия"
    assert track.artist == "Неизвестный исполнитель"


def test_non_http_cover_is_ignored(ydl):
    ydl.info = {"entries": [entry(thumbnail="javascript:alert(1)")]}
    assert run("song")[0].cover_url is None


# ---------- несколько результатов, мусор в выдаче ----------

def test_returns_several_results_in_order(ydl):
    ydl.info = {"entries": [entry(f"T{i}", url=f"https://soundcloud.com/a/t{i}") for i in range(4)]}
    assert [t.title for t in run("t")] == ["T0", "T1", "T2", "T3"]
    assert ydl.targets == [("scsearch10:t", False)]


def test_skips_broken_entries_and_duplicates(ydl):
    ydl.info = {
        "entries": [
            entry("One", url="https://soundcloud.com/a/one"),
            None,
            "строка вместо словаря",
            {"title": "Без ссылки", "uploader": "x"},
            entry("Не ссылка", url="ftp://example.com/x"),
            entry("One again", url="https://soundcloud.com/a/one"),
            entry("Two", url="https://soundcloud.com/a/two"),
        ]
    }
    assert [t.title for t in run("x")] == ["One", "Two"]


def test_limit_is_respected(ydl):
    ydl.info = {"entries": [entry(f"T{i}", url=f"https://soundcloud.com/a/t{i}") for i in range(8)]}
    assert len(run("t", limit=3)) == 3
    assert ydl.targets[-1][0] == "scsearch3:t"


@pytest.mark.parametrize("limit, expected", [(0, "scsearch1:t"), (-5, "scsearch1:t"), (1000, "scsearch50:t")])
def test_limit_is_clamped(ydl, limit, expected):
    ydl.info = {"entries": []}
    run("t", limit=limit)
    assert ydl.targets[-1][0] == expected


# ---------- поиск по названию и по исполнителю ----------

@pytest.fixture
def mixed_results(ydl):
    ydl.info = {
        "entries": [
            entry("Группа крови", "Кино", "https://soundcloud.com/kino/gruppa-krovi"),
            entry("Кино — ремикс", "DJ Mix", "https://soundcloud.com/dj/kino-remix"),
            entry("Peep Forever", "lilpeep", "https://soundcloud.com/lilpeep/forever"),
        ]
    }


def test_any_returns_everything(mixed_results):
    assert len(run("кино", SearchType.ANY)) == 3


def test_track_search_matches_title_only(mixed_results):
    assert [t.title for t in run("кино", SearchType.TRACK)] == ["Кино — ремикс"]


def test_artist_search_matches_artist_only(mixed_results):
    assert [t.artist for t in run("кино", SearchType.ARTIST)] == ["Кино"]


def test_artist_search_ignores_spaces_and_case(mixed_results):
    assert [t.artist for t in run("Lil Peep", SearchType.ARTIST)] == ["lilpeep"]


def test_track_search_needs_all_words(mixed_results):
    assert [t.title for t in run("группа крови", SearchType.TRACK)] == ["Группа крови"]
    assert run("группа крови звезда", SearchType.TRACK) == []


def test_search_type_accepts_plain_string(mixed_results):
    assert len(run("кино", "artist")) == 1


# ---------- пустые запросы и «ничего не найдено» ----------

@pytest.mark.parametrize("query", ["", "   ", "\n\t ", None, 123])
def test_empty_query_raises_and_makes_no_request(ydl, query):
    with pytest.raises(EmptyQueryError):
        run(query)
    assert ydl.targets == []


@pytest.mark.parametrize("info", [None, {}, {"entries": []}, {"entries": None}])
def test_nothing_found_is_empty_list(ydl, info):
    ydl.info = info
    assert run("несуществующий трек") == []


def test_filters_can_leave_nothing(mixed_results):
    assert run("несуществующий", SearchType.ARTIST) == []


def test_query_whitespace_is_collapsed(ydl):
    ydl.info = {"entries": []}
    run("  кино \n  группа\tкрови  ")
    assert ydl.targets[-1][0] == "scsearch10:кино группа крови"


def test_too_long_query_is_truncated(ydl):
    ydl.info = {"entries": []}
    run("а" * 1000)
    assert len(ydl.targets[-1][0]) == len("scsearch10:") + sc_search.MAX_QUERY_LENGTH


# ---------- сбои сервиса ----------

def test_service_failure_becomes_search_service_error(ydl):
    ydl.error = Exception("HTTP Error 503")
    with pytest.raises(SearchServiceError):
        run("кино")


# ---------- длительность ----------

@pytest.mark.parametrize(
    "seconds, expected",
    [(None, ""), (0, ""), (5, "0:05"), (65, "1:05"), (600, "10:00"), (3600, "1:00:00"), (3725, "1:02:05")],
)
def test_format_duration(seconds, expected):
    assert format_duration(seconds) == expected
