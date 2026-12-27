"""Offline checks for calendar-aware news and dashboard rendering."""
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from src import builder, news_curator
from src.calendar_news import calendar_picks

NOW = datetime(2026, 12, 27, 15, tzinfo=timezone.utc)


def story(headline, slug, lede=""):
    return {"headline": headline, "url": f"https://example.org/{slug}",
            "source": "Daily", "category": "World", "lede": lede}


class CalendarNewsTests(TestCase):
    def test_title_location_and_policy_ranking(self):
        cal = {
            "today": [{"summary": "Trip to Chicago", "all_day": True}],
            "tomorrow": [{"summary": "Health care board meeting"}],
            "lookahead": [{"summary": "Workshop", "location": "Portland, OR",
                           "_look_day": "2027-01-02"}],
        }
        stories = [
            story("Healthcare company reports earnings", "earnings"),
            story("New rules for Medicaid coverage", "policy"),
            story("Travel advisory", "weather", "Snow expected in Portland"),
            story("Chicago expands bus service", "bus"),
        ]
        picks = calendar_picks(cal, stories, NOW)
        self.assertEqual([p["story"] for p in picks], [stories[3], stories[1], stories[2]])
        self.assertEqual([p["day"] for p in picks], ["Today", "Tomorrow", "Sat, Jan 02"])

    def test_no_spurious_matches(self):
        cal = {"today": [{"summary": "Healthcare board meeting", "location": "Microsoft Teams"},
                         {"summary": "Trip to Chicago"}]}
        stories = [story("Board votes on policy at annual meeting", "board"),
                   story("Microsoft announces new Teams features", "teams"),
                   story("Chicagoans travel for holidays", "travel"),
                   story("Driver taken to hospital", "crash"),
                   {"headline": "Chicago", "url": "javascript:alert(1)"}]
        self.assertEqual(calendar_picks(cal, stories, NOW), [])
        self.assertEqual(calendar_picks(None, stories, NOW), [])

    def test_event_window_and_duplicates(self):
        cal = {
            "today": [{"summary": "Boston", "end": "2026-12-27T07:00:00-07:00"},
                      {"summary": "Chicago", "start": "2026-12-27T14:00:00Z",
                       "end": "2026-12-27T17:00:00Z"}],
            "tomorrow": [{"summary": name} for name in
                         ("Chicago", "Detroit", "Portland", "Seattle", "Denver")],
            "lookahead": [{"summary": "London", "_look_day": "2027-01-04"}],
        }
        stories = [story("Boston and London", "old"), story("Chicago and Detroit", "one"),
                   story("Chicago", "two"), story("Portland", "three"),
                   story("Seattle", "four"), story("Denver", "five")]
        picks = calendar_picks(cal, stories, NOW)
        self.assertEqual([p["event"] for p in picks], ["Chicago", "Portland", "Seattle"])
        self.assertEqual(calendar_picks(cal, stories[:1], NOW), [])
        cal["fetched_at"] = "2026-12-24T00:00:00Z"
        self.assertEqual(calendar_picks(cal, stories, NOW), [])

    def test_page_includes_set_aside_stories_only_when_relevant(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "unselected.json"
        path.write_text(json.dumps([story("Chicago <rail> & road", "local")]))
        self.enterContext(patch.object(news_curator, "UNSELECTED_STORIES_FILE", path))
        cal = {"tomorrow": [{"summary": "Chicago <trip>", "all_day": True}]}
        for name, value in (("load_weather", None), ("load_calendar", cal),
                            ("load_news", [story("Other news", "other")]),
                            ("news_categories", ["World"]), ("get_news_curation_enabled", True)):
            self.enterContext(patch.object(builder, name, return_value=value))
        self.enterContext(patch.object(builder, "AI_SUMMARY_ENABLED", False))
        html = builder.build_page()
        self.assertIn("Tomorrow · Chicago &lt;trip&gt;", html)
        self.assertIn("Chicago &lt;rail&gt; &amp; road", html)
        self.assertEqual(html.count('class="story-card"'), 1)
        cal.clear()
        self.assertNotIn('id="calendar-news-title"', builder.build_page())
