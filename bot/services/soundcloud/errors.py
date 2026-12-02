class SoundCloudError(Exception):
    """Базовая ошибка SoundCloud."""


class TrackNotFound(SoundCloudError):
    """Трек не найден."""


class TrackPrivate(SoundCloudError):
    """Трек приватный или недоступен."""


class TrackTooLong(SoundCloudError):
    """Трек не влезает в лимит Telegram на размер файла (50 МБ для ботов)."""


class FfmpegNotFound(SoundCloudError):
    """На сервере нет ffmpeg/ffprobe, конвертация в mp3 невозможна."""


class SoundCloudAPIError(SoundCloudError):
    """Ошибка API или сети."""


def map_download_error(exc: Exception) -> SoundCloudError:
    """Превращает произвольное исключение yt-dlp в нашу ошибку по тексту сообщения.

    Наши собственные ошибки возвращаются как есть, чтобы их не «перезаворачивали».
    """
    if isinstance(exc, SoundCloudError):
        return exc

    text = str(exc).lower()

    # Проверяем ffmpeg первым: сообщение "ffmpeg not found" содержит "not found",
    # но это проблема сервера, а не отсутствие трека.
    if "ffmpeg" in text or "ffprobe" in text:
        return FfmpegNotFound(str(exc))
    if "http error 404" in text or "not found" in text or "does not exist" in text:
        return TrackNotFound(str(exc))
    if (
        "http error 403" in text
        or "private" in text
        or "not available" in text
        or "geo" in text
        or "restricted" in text
    ):
        return TrackPrivate(str(exc))
    return SoundCloudAPIError(str(exc))
