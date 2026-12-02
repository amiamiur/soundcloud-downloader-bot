import asyncio
import sys
import types

import pytest

# Тесты не должны ходить в SoundCloud. Если yt-dlp не установлен, подставляем пустую заглушку,
# а сам YoutubeDL в тестах всё равно заменяется на FakeYDL.
try:
    import yt_dlp  # noqa: F401
except ImportError:
    sys.modules["yt_dlp"] = types.ModuleType("yt_dlp")

from bot.services.messages import human_error, safe_filename, track_button_label
from bot.services.pick_cache import PickCache
from bot.services.soundcloud import client as sc_client
from bot.services.soundcloud.errors import (
    FfmpegNotFound,
    SoundCloudAPIError,
    SoundCloudError,
    TrackNotFound,
    TrackPrivate,
    TrackTooLong,
    map_download_error,
)
from bot.services.soundcloud.models import TrackInfo, format_duration


# ---------- модели и тексты ----------

@pytest.mark.parametrize(
    "seconds, expected",
    [(None, ""), (0, ""), (5, "0:05"), (65, "1:05"), (600, "10:00"), (3600, "1:00:00"), (3725, "1:02:05"), (65.9, "1:05")],
)
def test_format_duration(seconds, expected):
    assert format_duration(seconds) == expected


def test_button_label_keeps_duration_when_truncated():
    track = TrackInfo(title="Очень длинное название трека " * 5, artist="Исполнитель", duration=225)
    label = track_button_label(track, max_len=40)
    assert len(label) <= 40
    assert label.endswith(" · 3:45")
    assert "…" in label


def test_button_label_short_track_unchanged():
    track = TrackInfo(title="Song", artist="Artist", duration=61)
    assert track_button_label(track) == "Artist — Song · 1:01"


def test_button_label_without_duration():
    assert track_button_label(TrackInfo(title="Song", artist="Artist")) == "Artist — Song"


def test_safe_filename_strips_forbidden_chars():
    name = safe_filename(TrackInfo(title='A/B: "C"?', artist="X|Y"))
    assert name.endswith(".mp3")
    assert not any(ch in name for ch in '\\/:*?"<>|')


def test_safe_filename_never_empty():
    assert safe_filename(TrackInfo(title="...", artist="  ")).endswith(".mp3")


def test_human_error_does_not_leak_internal_text():
    secret = "Traceback token=12345"
    for exc in (RuntimeError(secret), SoundCloudAPIError(secret), TrackNotFound(secret), FfmpegNotFound(secret)):
        assert secret not in human_error(exc)
        assert human_error(exc)


def test_human_error_distinguishes_cases():
    texts = {
        human_error(TrackNotFound()),
        human_error(TrackPrivate()),
        human_error(TrackTooLong()),
        human_error(SoundCloudAPIError()),
        human_error(RuntimeError()),
    }
    assert len(texts) == 5


# ---------- классификация ошибок yt-dlp ----------

def test_map_error_404_is_not_found():
    assert isinstance(map_download_error(Exception("HTTP Error 404: Not Found")), TrackNotFound)


def test_map_error_403_is_private():
    assert isinstance(map_download_error(Exception("HTTP Error 403: Forbidden")), TrackPrivate)


def test_map_error_missing_ffmpeg_is_not_reported_as_missing_track():
    exc = Exception("ERROR: Postprocessing: ffprobe and ffmpeg not found. Please install")
    mapped = map_download_error(exc)
    assert isinstance(mapped, FfmpegNotFound)
    assert not isinstance(mapped, TrackNotFound)


def test_map_error_unknown_is_api_error():
    assert isinstance(map_download_error(Exception("connection reset")), SoundCloudAPIError)


def test_map_error_keeps_own_errors():
    original = TrackTooLong("x")
    assert map_download_error(original) is original


# ---------- кэш выбора ----------

def test_pick_cache_roundtrip_and_token_format():
    cache = PickCache()
    tracks = [TrackInfo("t", "a", url="u")]
    token = cache.put(tracks)
    assert cache.get(token) == tracks
    assert "|" not in token
    assert len(f"pick|{token}|4") < 64


def test_pick_cache_evicts_oldest():
    cache = PickCache(maxsize=2)
    first = cache.put([TrackInfo("1", "a")])
    cache.put([TrackInfo("2", "a")])
    cache.put([TrackInfo("3", "a")])
    assert cache.get(first) is None


def test_pick_cache_unknown_token():
    assert PickCache().get("nope") is None


# ---------- клиент с подставным yt-dlp ----------

class FakeYDL:
    """Минимальная замена yt_dlp.YoutubeDL: запоминает вызовы и отдаёт заготовленный ответ."""

    search_result: dict | None = None
    info_result: dict | None = None
    error: Exception | None = None
    calls: list = []

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, target, download=False):
        FakeYDL.calls.append((target, download, self.opts))
        if FakeYDL.error:
            raise FakeYDL.error
        if download:
            import os

            workdir = os.path.dirname(self.opts["outtmpl"])
            with open(os.path.join(workdir, "123.mp3"), "wb") as fh:
                fh.write(b"x" * 1000)
            return FakeYDL.info_result
        if target.startswith("scsearch"):
            return FakeYDL.search_result
        return FakeYDL.info_result


@pytest.fixture
def fake_ydl(monkeypatch, tmp_path):
    FakeYDL.search_result = None
    FakeYDL.info_result = None
    FakeYDL.error = None
    FakeYDL.calls = []
    monkeypatch.setattr(sc_client.yt_dlp, "YoutubeDL", FakeYDL, raising=False)
    monkeypatch.setattr(sc_client, "DOWNLOAD_ROOT", tmp_path / "downloads")
    return FakeYDL


def entry(title="Song", uploader="Artist", url="https://soundcloud.com/a/s", duration=200, **extra):
    return {"title": title, "uploader": uploader, "webpage_url": url, "duration": duration, **extra}


def test_search_returns_track_infos_and_skips_junk(fake_ydl):
    fake_ydl.search_result = {
        "entries": [
            entry("One", url="https://soundcloud.com/a/one"),
            None,                                                         # битая запись
            entry("Mix", url="https://soundcloud.com/a/mix", duration=2 * 3600),  # слишком длинный
            entry("One again", url="https://soundcloud.com/a/one"),       # дубль ссылки
            {"title": "No url", "uploader": "x"},                         # без ссылки
            entry(title=None, uploader=None, url="https://soundcloud.com/a/three", duration=None),
        ]
    }
    tracks = asyncio.run(sc_client.SoundCloudClient().search_multiple("  query  ", limit=5))

    assert [t.url for t in tracks] == ["https://soundcloud.com/a/one", "https://soundcloud.com/a/three"]
    assert tracks[0].duration == 200 and tracks[0].duration_str == "3:20"
    assert tracks[1].title == "Без названия" and tracks[1].artist == "Неизвестен"
    assert fake_ydl.calls[0][0] == "scsearch5:query"
    assert fake_ydl.calls[0][1] is False  # поиск ничего не скачивает


def test_search_empty_query_makes_no_request(fake_ydl):
    assert asyncio.run(sc_client.SoundCloudClient().search_multiple("   ")) == []
    assert fake_ydl.calls == []


def test_search_no_entries(fake_ydl):
    fake_ydl.search_result = {"entries": []}
    assert asyncio.run(sc_client.SoundCloudClient().search_multiple("zzz")) == []


def test_search_network_error_is_not_silent(fake_ydl):
    fake_ydl.error = Exception("connection reset")
    with pytest.raises(SoundCloudAPIError):
        asyncio.run(sc_client.SoundCloudClient().search_multiple("abc"))


def test_resolve_maps_404(fake_ydl):
    fake_ydl.error = Exception("HTTP Error 404: Not Found")
    with pytest.raises(TrackNotFound):
        asyncio.run(sc_client.SoundCloudClient().resolve("https://soundcloud.com/a/b"))


def test_resolve_empty_info_is_not_found(fake_ydl):
    fake_ydl.info_result = None
    with pytest.raises(TrackNotFound):
        asyncio.run(sc_client.SoundCloudClient().resolve("https://soundcloud.com/a/b"))


def test_check_limits_rejects_long_track():
    long_track = TrackInfo("t", "a", duration=sc_client.MAX_DURATION_SEC + 1)
    with pytest.raises(TrackTooLong):
        sc_client.SoundCloudClient.check_limits(long_track)
    sc_client.SoundCloudClient.check_limits(TrackInfo("t", "a", duration=60))
    sc_client.SoundCloudClient.check_limits(TrackInfo("t", "a"))  # длительность неизвестна


def test_download_uses_isolated_dir_and_cleans_up(fake_ydl):
    fake_ydl.info_result = entry("Song", url="https://soundcloud.com/a/s")

    async def scenario():
        c = sc_client.SoundCloudClient()
        first, second = await asyncio.gather(
            c.download_audio("https://soundcloud.com/a/s"),
            c.download_audio("https://soundcloud.com/a/s"),
        )
        return first, second

    first, second = asyncio.run(scenario())
    try:
        # одновременные скачивания не затирают друг друга
        assert first.path != second.path
        assert first.path.exists() and second.path.exists()
        assert first.info.title == "Song"
    finally:
        first.cleanup()
        second.cleanup()
    assert not first.path.exists() and not second.path.exists()
    assert not first.path.parent.exists()


def test_download_too_large_is_rejected_and_cleaned(fake_ydl, monkeypatch, tmp_path):
    fake_ydl.info_result = entry()
    monkeypatch.setattr(sc_client, "TELEGRAM_MAX_BYTES", 10)
    with pytest.raises(TrackTooLong):
        asyncio.run(sc_client.SoundCloudClient().download_audio("https://soundcloud.com/a/s"))
    assert list((tmp_path / "downloads").iterdir()) == []


def test_download_error_cleans_workdir_and_maps_error(fake_ydl, tmp_path):
    fake_ydl.error = Exception("HTTP Error 403: Forbidden")
    with pytest.raises(TrackPrivate):
        asyncio.run(sc_client.SoundCloudClient().download_audio("https://soundcloud.com/a/s"))
    assert list((tmp_path / "downloads").iterdir()) == []


def test_download_passes_mp3_postprocessor(fake_ydl):
    fake_ydl.info_result = entry()
    result = asyncio.run(sc_client.SoundCloudClient().download_audio("https://soundcloud.com/a/s"))
    result.cleanup()
    opts = fake_ydl.calls[0][2]
    assert opts["postprocessors"][0]["preferredcodec"] == "mp3"
    assert opts["noplaylist"] is True
    assert "%(id)s" in opts["outtmpl"]
