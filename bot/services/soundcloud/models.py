from dataclasses import dataclass


def format_duration(seconds: int | float | None) -> str:
    """65 -> '1:05', 3725 -> '1:02:05'. Для пустой длительности возвращает ''."""
    if not seconds:
        return ""
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


@dataclass
class TrackInfo:
    title: str
    artist: str
    artwork_url: str | None = None
    url: str | None = None
    duration: int | None = None  # секунды

    @property
    def duration_str(self) -> str:
        return format_duration(self.duration)

    @property
    def display_name(self) -> str:
        return f"{self.artist} — {self.title}"
