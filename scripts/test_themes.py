"""Offline checks for page themes: sun times, settings, and rendering."""
import re
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from src import app_settings, builder, server
from src.config import BASE_DIR
from src.themes import DEFAULT_THEME, THEMES, phase_at, sun_minutes, theme_context

DENVER = (39.7392, -104.9903, ZoneInfo("America/Denver"))


class SunTests(TestCase):
    def assert_sun(self, year, month, day, place, sunrise, sunset):
        lat, lon, tz = place
        actual = sun_minutes(datetime(year, month, day, 3, tzinfo=tz), lat, lon)
        for got, (hour, minute) in zip(actual, (sunrise, sunset)):
            self.assertAlmostEqual(got, hour * 60 + minute, delta=5)

    def test_matches_published_times(self):
        self.assert_sun(2026, 12, 21, DENVER, (7, 17), (16, 39))
        self.assert_sun(2026, 6, 21, DENVER, (5, 32), (20, 31))
        self.assert_sun(2026, 6, 21, (-33.8688, 151.2093, ZoneInfo("Australia/Sydney")), (7, 0), (16, 54))

    def test_places_without_a_usable_sunrise_fall_back(self):
        noon = datetime(2026, 6, 21, 12, tzinfo=timezone.utc)
        self.assertEqual(sun_minutes(noon, 78.2, 15.6), (360, 1080))  # midnight sun
        self.assertEqual(sun_minutes(noon, 90, 0), (360, 1080))
        self.assertEqual(sun_minutes(noon, 39.7, -105), (360, 1080))  # UTC clock in Denver

    def test_phases(self):
        for minute, phase in ((0, "night"), (314, "night"), (315, "dawn"), (464, "dawn"), (465, "day"),
                              (1004, "day"), (1005, "dusk"), (1119, "dusk"), (1120, "night"), (1439, "night")):
            self.assertEqual(phase_at(minute, 360, 1080), phase, minute)


class ThemeSettingTests(TestCase):
    def validate(self, current="paper", **extra):
        payload = {**app_settings._env_defaults(), **extra}
        if "theme" not in extra:
            payload.pop("theme")
        with patch.object(app_settings, "load_settings", return_value={**payload, "theme": current}):
            return server._validate_settings(payload)

    def test_valid_theme_is_saved(self):
        for theme in THEMES:
            cleaned, error = self.validate(theme=theme)
            self.assertEqual(error, "")
            self.assertEqual(cleaned["theme"], theme)

    def test_unknown_theme_is_rejected_and_missing_theme_is_kept(self):
        cleaned, error = self.validate(theme="nope")
        self.assertIsNone(cleaned)
        self.assertIn("Theme must be one of", error)
        self.assertEqual(self.validate(current="canyon")[0]["theme"], "canyon")

    def test_unusable_saved_theme_falls_back(self):
        for saved in ("nope", None, 3, ["paper"]):
            with patch.object(app_settings, "load_settings", return_value={"theme": saved}):
                self.assertEqual(app_settings.get_theme(), DEFAULT_THEME)


class ThemePageTests(TestCase):
    def build(self, theme):
        for name, value in (("load_weather", None), ("load_calendar", None), ("load_news", []),
                            ("news_categories", ["World"]), ("get_news_curation_enabled", False),
                            ("get_theme", theme)):
            self.enterContext(patch.object(builder, name, return_value=value))
        self.enterContext(patch.object(builder, "AI_SUMMARY_ENABLED", False))
        return builder.build_page()

    def test_original_design_loads_no_theme_files(self):
        html = self.build("paper")
        for text in ("themes.css", "themes.js", "data-theme=", 'class="scene"', "theme-ground", "theme-light"):
            self.assertNotIn(text, html)
        self.assertRegex(html, r'value="paper" checked')

    def test_illustrated_themes_load_their_files(self):
        for theme in THEMES:
            if theme == DEFAULT_THEME:
                continue
            html = self.build(theme)
            self.assertIn(f'data-theme="{theme}"', html)
            self.assertRegex(html, r"/static/themes\.css\?v=[0-9a-f]{8}")
            self.assertRegex(html, r"/static/themes\.js\?v=[0-9a-f]{8}")
            self.assertEqual(re.findall(r'value="(\w+)" checked', html), [theme])

    def test_every_theme_has_artwork_and_four_palettes(self):
        css = (BASE_DIR / "src" / "static" / "themes.css").read_text()
        js = (BASE_DIR / "src" / "static" / "themes.js").read_text()
        for theme in set(THEMES) - {DEFAULT_THEME}:
            self.assertIn(f"[data-theme={theme}] {{", css)
            for phase in ("day", "dusk", "night"):
                self.assertIn(f"[data-theme={theme}][data-phase={phase}] {{", css)
            self.assertRegex(js, rf"\b{theme}\b")
        self.assertEqual(theme_context("canyon", datetime.now(DENVER[2]), *DENVER[:2])["illustrated"], True)
