import sys
import types

try:
    import yt_dlp  # noqa: F401
except ImportError:
    sys.modules["yt_dlp"] = types.ModuleType("yt_dlp")

from bot.services.sc_search import SearchType, TrackResult
from bot.services.search_sessions import SearchSessionStore


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def tracks(count=3):
    return [TrackResult(title=f"T{i}", artist="A", url=f"https://soundcloud.com/a/{i}") for i in range(count)]


def test_create_and_get():
    store = SearchSessionStore()
    session_id = store.create(42, "кино", SearchType.ARTIST, tracks())
    session = store.get(session_id)

    assert session.owner_id == 42
    assert session.query == "кино"
    assert session.search_type is SearchType.ARTIST
    assert len(session.results) == 3


def test_session_id_is_short_and_has_no_separator():
    session_id = SearchSessionStore().create(1, "q", SearchType.ANY, tracks())
    assert "|" not in session_id
    assert len(f"s|{session_id}|t|999999") <= 64


def test_unknown_session_returns_none():
    assert SearchSessionStore().get("нет такой") is None


def test_sessions_expire_after_ttl():
    clock = FakeClock()
    store = SearchSessionStore(ttl_seconds=60, clock=clock)
    session_id = store.create(1, "q", SearchType.ANY, tracks())

    clock.now += 59
    assert store.get(session_id) is not None

    clock.now += 2
    assert store.get(session_id) is None
    assert store.get(session_id) is None  # повторно тоже None, без ошибок


def test_oldest_sessions_are_evicted_when_store_is_full():
    store = SearchSessionStore(max_sessions=2)
    first = store.create(1, "a", SearchType.ANY, tracks())
    second = store.create(1, "b", SearchType.ANY, tracks())
    third = store.create(1, "c", SearchType.ANY, tracks())

    assert store.get(first) is None
    assert store.get(second) is not None
    assert store.get(third) is not None


def test_expired_sessions_are_purged_on_create():
    clock = FakeClock()
    store = SearchSessionStore(ttl_seconds=10, clock=clock)
    old = store.create(1, "old", SearchType.ANY, tracks())
    clock.now += 100
    store.create(1, "new", SearchType.ANY, tracks())
    assert store.get(old) is None


def test_results_are_copied_into_session():
    store = SearchSessionStore()
    results = tracks()
    session_id = store.create(1, "q", SearchType.ANY, results)
    results.clear()
    assert len(store.get(session_id).results) == 3


def test_cancel_for_owner_removes_only_that_users_sessions():
    store = SearchSessionStore()
    mine_1 = store.create(1, "a", SearchType.ANY, tracks())
    mine_2 = store.create(1, "b", SearchType.TRACK, tracks())
    other = store.create(2, "c", SearchType.ANY, tracks())

    assert store.cancel_for_owner(1) == 2
    assert store.get(mine_1) is None
    assert store.get(mine_2) is None
    assert store.get(other) is not None


def test_cancel_without_sessions_is_safe_and_repeatable():
    store = SearchSessionStore()
    assert store.cancel_for_owner(1) == 0
    store.create(1, "a", SearchType.ANY, tracks())
    assert store.cancel_for_owner(1) == 1
    assert store.cancel_for_owner(1) == 0


def test_new_search_works_after_cancel():
    store = SearchSessionStore()
    store.create(1, "a", SearchType.ANY, tracks())
    store.cancel_for_owner(1)
    new_id = store.create(1, "b", SearchType.ANY, tracks())
    assert store.get(new_id).query == "b"
