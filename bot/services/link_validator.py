from urllib.parse import urlparse


ALLOWED_HOSTS = {"soundcloud.com", "www.soundcloud.com"}
RESERVED_PATHS = {
    "discover", "stream", "you", "upload", "settings", "search",
    "charts", "jobs", "pages", "stations", "tags", "groups", "sets",
}


def is_valid_soundcloud_url(url: str) -> bool:
    """Return True only for an HTTP(S) URL to an individual SoundCloud track.

    This validates URL structure, not whether the track exists or is playable.
    Availability is checked later by yt-dlp.
    """
    if not isinstance(url, str) or not url.strip():
        return False

    try:
        parsed = urlparse(url.strip())
        if parsed.scheme.lower() not in {"http", "https"}:
            return False
        if parsed.username or parsed.password:
            return False
        if parsed.port not in (None, 80, 443):
            return False

        hostname = (parsed.hostname or "").lower()
        if hostname not in ALLOWED_HOSTS:
            return False

        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) != 2:
            return False

        artist, track = parts
        if artist.lower() in RESERVED_PATHS or track.lower() in RESERVED_PATHS:
            return False
        if artist.startswith("-") or track.startswith("-"):
            return False
        if not artist.strip() or not track.strip():
            return False

        # URL fragments are ignored; query strings are allowed because
        # SoundCloud share links commonly contain tracking parameters.
        return True
    except ValueError:
        return False
