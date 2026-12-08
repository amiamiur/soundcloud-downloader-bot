"""Хранилище результатов поиска для кнопок в Telegram (задание #14).

В callback_data Telegram помещается всего 64 байта, поэтому в кнопку кладём короткий
идентификатор сессии, а сами результаты храним здесь. Сессии устаревают по времени и
вытесняются при переполнении: после этого нажатие кнопки считается устаревшим.
"""

import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

from bot.services.sc_search import SearchType, TrackResult


@dataclass
class SearchSession:
    owner_id: int
    query: str
    search_type: SearchType
    results: list[TrackResult]
    created_at: float


class SearchSessionStore:
    def __init__(
        self,
        ttl_seconds: float = 30 * 60,
        max_sessions: int = 1000,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._ttl = ttl_seconds
        self._max = max_sessions
        self._clock = clock
        self._sessions: OrderedDict[str, SearchSession] = OrderedDict()

    def create(
        self,
        owner_id: int,
        query: str,
        search_type: SearchType,
        results: list[TrackResult],
    ) -> str:
        self._purge_expired()
        session_id = secrets.token_urlsafe(6)  # 8 символов, без «|»
        self._sessions[session_id] = SearchSession(
            owner_id=owner_id,
            query=query,
            search_type=search_type,
            results=list(results),
            created_at=self._clock(),
        )
        while len(self._sessions) > self._max:
            self._sessions.popitem(last=False)
        return session_id

    def get(self, session_id: str) -> SearchSession | None:
        session = self._sessions.get(session_id)
        if session is None:
            return None
        if self._is_expired(session):
            del self._sessions[session_id]
            return None
        return session

    def cancel_for_owner(self, owner_id: int) -> int:
        """Удаляет все активные сессии пользователя и возвращает их число.

        Кнопки под старыми результатами после этого считаются устаревшими.
        """
        self._purge_expired()
        ids = [sid for sid, s in self._sessions.items() if s.owner_id == owner_id]
        for sid in ids:
            del self._sessions[sid]
        return len(ids)

    def _is_expired(self, session: SearchSession) -> bool:
        return self._clock() - session.created_at > self._ttl

    def _purge_expired(self) -> None:
        # Сессии лежат в порядке создания, поэтому достаточно снимать устаревшие с начала
        while self._sessions:
            oldest_id, oldest = next(iter(self._sessions.items()))
            if not self._is_expired(oldest):
                break
            del self._sessions[oldest_id]
