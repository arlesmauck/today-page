"""Page themes, and the sunrise/sunset times their scenes follow.

"paper" is the original design and loads no theme assets. Every other theme is
an illustrated place, styled by static/themes.css and drawn by static/themes.js.
Each scene has four phases (dawn, day, dusk, night) tied to the sun at the
configured location.
"""
import hashlib
import math
from datetime import datetime

from src.config import BASE_DIR

DEFAULT_THEME = "paper"

_GOOGLE_FONTS = "https://fonts.googleapis.com/css2?display=swap&family="

# id → name shown in Settings, and the Google Fonts families the theme needs
THEMES: dict[str, dict] = {
    "paper": {"name": "Morning Paper", "fonts": None},
    "daybreak": {"name": "Daybreak", "fonts": "Young+Serif&family=Figtree:wght@400;500;600"},
    "windowsill": {"name": "Windowsill", "fonts": "Hedvig+Letters+Serif:opsz@12..24&family=Hedvig+Letters+Sans"},
    "lighthouse": {"name": "Lighthouse", "fonts": "Federo&family=Mulish:wght@400;500;600"},
    "rooftops": {"name": "Rooftops", "fonts": "Yeseva+One&family=Karla:wght@400;500;600"},
    "canyon": {"name": "Canyon", "fonts": "League+Gothic&family=Epilogue:wght@400;500;600;700"},
}

# Used where the sun does not rise or set that day (minutes after midnight)
_FALLBACK_SUN = (6 * 60, 18 * 60)


def fonts_url(theme: str) -> str | None:
    fonts = THEMES[theme]["fonts"]
    return _GOOGLE_FONTS + fonts if fonts else None


def assets_version() -> str:
    """Short content hash so browsers pick up new theme files after an upgrade."""
    digest = hashlib.sha256()
    for name in ("themes.css", "themes.js"):
        try:
            digest.update((BASE_DIR / "src" / "static" / name).read_bytes())
        except OSError:
            pass
    return digest.hexdigest()[:8]


def sun_minutes(now: datetime, latitude: float, longitude: float) -> tuple[int, int]:
    """Sunrise and sunset on now's date, as minutes after local midnight.

    NOAA's general solar position approximation, good to a few minutes.
    `now` must be timezone-aware.
    """
    # Local noon, so the UTC offset is right on days the clocks change
    noon = now.replace(hour=12, minute=0, second=0, microsecond=0)
    g = 2 * math.pi / 365 * (noon.timetuple().tm_yday - 1)
    equation_of_time = 229.18 * (
        0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
        - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g)
    )
    declination = (
        0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g)
        - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
        - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g)
    )
    lat = math.radians(max(-89.9, min(89.9, latitude)))
    cos_hour_angle = (
        math.cos(math.radians(90.833)) / (math.cos(lat) * math.cos(declination))
        - math.tan(lat) * math.tan(declination)
    )
    if not -1 <= cos_hour_angle <= 1:
        return _FALLBACK_SUN  # polar day or night
    hour_angle = math.degrees(math.acos(cos_hour_angle))
    solar_noon = 720 - 4 * longitude - equation_of_time + noon.utcoffset().total_seconds() / 60
    sunrise = round(solar_noon - 4 * hour_angle)
    sunset = round(solar_noon + 4 * hour_angle)
    if sunrise < 0 or sunset > 1440:
        return _FALLBACK_SUN  # the timezone is far from the location's longitude
    return sunrise, sunset


def phase_at(minute: int, sunrise: int, sunset: int) -> str:
    """Scene phase for a local minute of the day. Keep in step with themes.js."""
    if sunrise - 45 <= minute < sunrise + 105:
        return "dawn"
    if sunset - 75 <= minute < sunset + 40:
        return "dusk"
    if sunrise <= minute < sunset:
        return "day"
    return "night"


def theme_context(theme: str, now: datetime, latitude: float, longitude: float) -> dict:
    """Template variables for a theme."""
    sunrise, sunset = sun_minutes(now, latitude, longitude)
    return {
        "id": theme,
        "illustrated": theme != DEFAULT_THEME,
        "fonts_url": fonts_url(theme),
        "assets_version": assets_version(),
        "sunrise": sunrise,
        "sunset": sunset,
        "phase": phase_at(now.hour * 60 + now.minute, sunrise, sunset),
    }
