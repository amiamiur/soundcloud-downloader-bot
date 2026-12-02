import secrets
from collections import OrderedDict

from bot.services.soundcloud.models import TrackInfo


class PickCache:
    """Кэш результатов поиска.

    В callback_data Telegram помещается всего 64 байта, поэтому в кнопку кладём
    короткий токен, а сами треки держим здесь. Старые записи вытесняются.
    """

    def __init__(self, maxsize: int = 2000):
        self._items: OrderedDict[str, list[TrackInfo]] = OrderedDict()
        self._maxsize = maxsize

    def put(self, tracks: list[TrackInfo]) -> str:
        token = secrets.token_urlsafe(6)  # 8 символов, без «|»
        self._items[token] = tracks
        while len(self._items) > self._maxsize:
            self._items.popitem(last=False)
        return token

    def get(self, token: str) -> list[TrackInfo] | None:
        return self._items.get(token)
