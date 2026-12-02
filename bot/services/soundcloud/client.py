import asyncio
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yt_dlp

from .errors import (
    SoundCloudAPIError,
    TrackNotFound,
    TrackTooLong,
    map_download_error,
)
from .models import TrackInfo

# Бот через обычный Bot API может отправить файл не больше 50 МБ.
# mp3 192 кбит/с ≈ 1,4 МБ в минуту, поэтому ~30 минут — разумный потолок.
TELEGRAM_MAX_BYTES = 49 * 1024 * 1024
MAX_DURATION_SEC = 30 * 60

DOWNLOAD_ROOT = Path("downloads")

# Не больше двух одновременных скачиваний/конвертаций, чтобы не положить сервер.
_download_slots = asyncio.Semaphore(2)


@dataclass
class DownloadedTrack:
    info: TrackInfo
    path: Path

    def cleanup(self) -> None:
        """Удаляет временную папку трека (у каждого скачивания она своя)."""
        shutil.rmtree(self.path.parent, ignore_errors=True)


def _to_track(entry: dict) -> TrackInfo:
    thumbnail = entry.get("thumbnail")
    if not thumbnail and entry.get("thumbnails"):
        thumbnail = entry["thumbnails"][-1].get("url")
    duration = entry.get("duration")
    return TrackInfo(
        title=entry.get("title") or "Без названия",
        artist=entry.get("uploader") or "Неизвестен",
        artwork_url=thumbnail,
        url=entry.get("webpage_url") or entry.get("url"),
        duration=int(duration) if duration else None,
    )


def _ffmpeg_location() -> str | None:
    """FFMPEG_LOCATION из .env, иначе ffmpeg из PATH, иначе папка запуска (как раньше)."""
    explicit = os.getenv("FFMPEG_LOCATION")
    if explicit:
        return explicit
    if shutil.which("ffmpeg"):
        return None  # yt-dlp сам найдёт ffmpeg в PATH
    return os.getcwd()


def _extract_sync(target: str):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(target, download=False)


def _download_sync(url: str, workdir: str):
    opts = {
        "format": "bestaudio/best",
        # id вместо названия: в названиях бывают символы, недопустимые в имени файла
        "outtmpl": os.path.join(workdir, "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 20,
        "retries": 3,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }
    location = _ffmpeg_location()
    if location:
        opts["ffmpeg_location"] = location
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=True)


class SoundCloudClient:
    @staticmethod
    async def _run(func, *args):
        """Запускает блокирующий код yt-dlp в потоке, чтобы бот не замирал для всех."""
        try:
            return await asyncio.to_thread(func, *args)
        except Exception as exc:
            raise map_download_error(exc) from exc

    @staticmethod
    def check_limits(track: TrackInfo) -> None:
        if track.duration and track.duration > MAX_DURATION_SEC:
            raise TrackTooLong(f"Длительность {track.duration_str}")

    async def resolve(self, url: str) -> TrackInfo:
        info = await self._run(_extract_sync, url)
        if not info:
            raise TrackNotFound(url)
        track = _to_track(info)
        track.url = track.url or url
        return track

    async def search_multiple(self, query: str, limit: int = 5) -> list[TrackInfo]:
        """Ищет треки по тексту. Слишком длинные записи (миксы) отбрасываются."""
        query = query.strip()
        if not query:
            return []

        info = await self._run(_extract_sync, f"scsearch{limit}:{query}")

        tracks: list[TrackInfo] = []
        seen_urls: set[str] = set()
        for entry in (info or {}).get("entries") or []:
            if not entry:
                continue
            track = _to_track(entry)
            if not track.url or track.url in seen_urls:
                continue
            if track.duration and track.duration > MAX_DURATION_SEC:
                continue
            seen_urls.add(track.url)
            tracks.append(track)
        return tracks

    async def download_audio(self, url: str) -> DownloadedTrack:
        """Скачивает трек в mp3. Вызывающий обязан вызвать .cleanup() после отправки."""
        async with _download_slots:
            DOWNLOAD_ROOT.mkdir(exist_ok=True)
            workdir = Path(tempfile.mkdtemp(dir=DOWNLOAD_ROOT))
            try:
                info = await self._run(_download_sync, url, str(workdir))

                mp3_files = sorted(workdir.glob("*.mp3"))
                if not mp3_files:
                    raise SoundCloudAPIError("После скачивания не найден mp3-файл")
                path = mp3_files[0]

                if path.stat().st_size > TELEGRAM_MAX_BYTES:
                    raise TrackTooLong("Файл больше лимита Telegram")

                track = _to_track(info or {})
                track.url = track.url or url
                return DownloadedTrack(info=track, path=path)
            except BaseException:
                shutil.rmtree(workdir, ignore_errors=True)
                raise
