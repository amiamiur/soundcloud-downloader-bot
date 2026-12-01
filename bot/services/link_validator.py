
from urllib.parse import urlparse


def is_valid_soundcloud_url(url: str) -> bool:
    """
    Проверяет структуру ссылки на отдельный трек SoundCloud.
    """

    if not url or not isinstance(url, str):
        return False

    try:
        parsed_url = urlparse(url.strip())

        if parsed_url.scheme not in ("http", "https"):
            return False

        hostname = (parsed_url.hostname or "").lower()

        allowed_hosts = {
            "soundcloud.com",
            "www.soundcloud.com",
        }

        if hostname not in allowed_hosts:
            return False

        # Проверяем структуру пути
        path_parts = [
            part for part in parsed_url.path.split("/")
            if part
        ]

        # Ссылка должна содержать исполнителя и название трека
        if len(path_parts) != 2:
            return False

        # Плейлисты не принимаем как отдельные треки
        if path_parts[1].lower() == "sets":
            return False

        return True

    except ValueError:
        return False
