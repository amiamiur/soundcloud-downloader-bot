
import asyncio
import shutil
import tempfile
import urllib.request
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import imageio_ffmpeg
import yt_dlp
from PIL import Image
from yt_dlp.utils import DownloadError


DOWNLOAD_ROOT = Path("downloads")
MAX_FILE_SIZE = 49 * 1024 * 1024
FFMPEG_EXE_PATH = imageio_ffmpeg.get_ffmpeg_exe()


class TrackDownloadUnavailableError(Exception):
    """Для трека не найден доступный формат Download."""


class SoundCloudDownloadError(Exception):
    """Ошибка получения или обработки аудио."""


@dataclass
class DownloadedAudio:
    title: str
    artist: str
    path: Path
    directory: Path
    thumbnail_path: Path | None = None

    def cleanup(self) -> None:
        """Удаляет временную директорию с аудиофайлом и обложкой."""
        shutil.rmtree(self.directory, ignore_errors=True)


def _download_sync(url: str, workdir: Path) -> dict:
    options = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": str(workdir / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 20,
        "retries": 2,
        "ffmpeg_location": FFMPEG_EXE_PATH,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=True)


def _download_thumbnail(info: dict, workdir: Path) -> Path | None:
    """Скачивает обложку и подготавливает JPEG для Telegram."""
    thumbnail_url = info.get("thumbnail")

    if not thumbnail_url:
        thumbnails = info.get("thumbnails") or []
        for thumbnail in reversed(thumbnails):
            if thumbnail.get("url"):
                thumbnail_url = thumbnail["url"]
                break

    if not thumbnail_url:
        return None

    try:
        request = urllib.request.Request(
            thumbnail_url,
            headers={"User-Agent": "Mozilla/5.0"},
        )

        with urllib.request.urlopen(request, timeout=15) as response:
            image_data = response.read()

        with Image.open(BytesIO(image_data)) as image:
            image = image.convert("RGB")
            image.thumbnail((320, 320))

            thumbnail_path = workdir / "cover.jpg"
            image.save(
                thumbnail_path,
                format="JPEG",
                quality=85,
                optimize=True,
            )

        if thumbnail_path.stat().st_size > 200 * 1024:
            with Image.open(thumbnail_path) as image:
                image.save(
                    thumbnail_path,
                    format="JPEG",
                    quality=70,
                    optimize=True,
                )

        if thumbnail_path.stat().st_size > 200 * 1024:
            return None

        return thumbnail_path

    except Exception:
        return None


async def download_track(url: str) -> DownloadedAudio:
    DOWNLOAD_ROOT.mkdir(parents=True, exist_ok=True)

    workdir = Path(
        tempfile.mkdtemp(
            prefix="soundcloud_",
            dir=DOWNLOAD_ROOT,
        )
    )

    try:
        info = await asyncio.to_thread(
            _download_sync,
            url,
            workdir,
        )

        mp3_files = list(workdir.glob("*.mp3"))

        if not mp3_files:
            raise SoundCloudDownloadError(
                "После обработки не найден MP3-файл."
            )

        audio_path = mp3_files[0]

        if audio_path.stat().st_size > MAX_FILE_SIZE:
            raise SoundCloudDownloadError(
                "Файл слишком большой для отправки через бота."
            )

        thumbnail_path = await asyncio.to_thread(
            _download_thumbnail,
            info,
            workdir,
        )

        return DownloadedAudio(
            title=info.get("title") or "Без названия",
            artist=info.get("uploader") or "Неизвестный исполнитель",
            path=audio_path,
            directory=workdir,
            thumbnail_path=thumbnail_path,
        )

    except DownloadError as exc:
        error_text = str(exc).lower()

        if "requested format is not available" in error_text:
            raise TrackDownloadUnavailableError(
                "Для этого трека недоступен официальный формат загрузки."
            ) from exc

        if "ffmpeg" in error_text:
            raise SoundCloudDownloadError(
                "Не удалось обработать аудио. Проверь установку FFmpeg."
            ) from exc

        raise SoundCloudDownloadError(
            "Не удалось получить аудиофайл SoundCloud."
        ) from exc

    except BaseException:
        shutil.rmtree(workdir, ignore_errors=True)
        raise
