"""Offline concurrency and refresh regressions. Run with python -m unittest scripts.test_performance."""
import asyncio
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from src import ai_summarizer as ai, calendar, news, news_clusterer, news_curator, scheduler


class PerformanceTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(ai, "CACHE_FILE", self.directory / "cache.json"))
        self.enterContext(patch.object(ai, "AI_SUMMARY_ENABLED", True))
        self.enterContext(patch.object(ai, "CONTEXT_ENABLED", False))
        self.enterContext(patch.object(ai, "_context_calls", 0))

    async def test_concurrent_clicks_and_cache_merge(self):
        barrier = asyncio.Barrier(2)

        async def summarize(headline, text):
            await asyncio.wait_for(barrier.wait(), 2)
            return headline, "detail"

        with (
            patch.object(ai, "_fetch_article_text", return_value=("x" * 200, True)) as fetch,
            patch.object(ai, "_call_llm", side_effect=summarize) as model,
        ):
            results = await asyncio.gather(*(ai.summarize_on_demand(k, k, "") for k in "aab"))
            self.assertEqual([r["brief"] for r in results], list("aab"))
            self.assertEqual(set(ai._load_cache()), {"a", "b"})
            await ai.summarize_on_demand("a", "a", "")
            self.assertEqual(fetch.await_count, 2)
            self.assertEqual(model.await_count, 2)

    async def test_context_limit_and_reset(self):
        with (
            patch.object(ai, "_fetch_article_text", return_value=("x" * 200, True)),
            patch.object(ai, "_call_llm", return_value=("brief", "detail")),
            patch.object(ai, "CONTEXT_ENABLED", True),
            patch.object(ai, "get_context_max_per_refresh", return_value=1),
            patch.object(ai, "_call_context_llm", return_value="context") as context,
        ):
            results = await asyncio.gather(*(ai.summarize_on_demand(k, k, "") for k in "ab"))
            self.assertEqual(sum("context" in r for r in results), 1)
            ai.reset_context_budget()
            await ai.summarize_on_demand("c", "c", "")
            self.assertEqual(context.await_count, 2)

    async def test_failure_can_retry(self):
        with patch.object(ai, "_get_summary", side_effect=[RuntimeError(), {"brief": "ok"}]):
            with self.assertRaises(RuntimeError):
                await ai.summarize_on_demand("a", "a", "")
            self.assertEqual(await ai.summarize_on_demand("a", "a", ""), {"brief": "ok"})

    def test_calendar_parse_once_across_dst(self):
        ics = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:all-day
SUMMARY:Trip
DTSTART;VALUE=DATE:20260307
DTEND;VALUE=DATE:20260309
END:VEVENT
BEGIN:VEVENT
UID:daily
SUMMARY:Meeting
DTSTART;TZID=America/Denver:20260307T090000
DTEND;TZID=America/Denver:20260307T100000
RRULE:FREQ=DAILY;COUNT=4
EXDATE;TZID=America/Denver:20260309T090000
END:VEVENT
BEGIN:VEVENT
UID:overnight
SUMMARY:Overnight
DTSTART:20260310T230000
DTEND:20260311T020000
END:VEVENT
END:VCALENDAR"""
        with (
            patch.object(calendar, "get_timezone", return_value=ZoneInfo("America/Denver")),
            patch.object(calendar.Calendar, "from_ical", wraps=calendar.Calendar.from_ical) as parse,
            patch.object(calendar, "_expand_rrule", wraps=calendar._expand_rrule) as expand,
        ):
            days = calendar._events_by_day(ics, date(2026, 3, 7), 8)
        self.assertEqual(parse.call_count, 1)
        self.assertEqual(expand.call_count, 1)
        self.assertEqual([[e["summary"] for e in day] for day in days], [
            ["Trip", "Meeting"], ["Trip", "Meeting"], [], ["Meeting", "Overnight"],
            ["Overnight"], [], [], [],
        ])
        self.assertEqual(days[1][1]["start"].hour, 9)
        self.assertNotEqual(days[0][1]["start"].utcoffset(), days[1][1]["start"].utcoffset())

    async def test_supplements_only_fill_gaps(self):
        extra = news.SUPPLEMENTARY_FEEDS[0][2]

        async def fetch(client, cat, url):
            ids = {"one": "ab", "two": "cc", extra: "cd"}[url]
            return [{"category": cat, "url": key} for key in ids]

        with (
            patch.object(news, "NEWS_FILE", self.directory / "news.json"),
            patch.object(news, "_load_feeds", return_value=[
                ("A", "one"), ("B", "two"), ("A", extra), ("B", extra)]),
            patch.object(news, "get_stories_per_category", return_value=1),
            patch.object(news, "_fetch_feed", side_effect=fetch) as feeds,
        ):
            stories = await news.refresh_news()
        self.assertEqual([s["url"] for s in stories], list("abcd"))
        self.assertEqual(feeds.await_count, 3)

    async def test_refresh_coalesces_settings_during_fetch(self):
        started, finish = asyncio.Event(), asyncio.Event()
        labels = []

        async def cycle(label):
            labels.append(label)
            started.set()
            await finish.wait()

        with patch.object(scheduler, "_run_once", side_effect=cycle):
            first = asyncio.create_task(scheduler.refresh_now())
            await asyncio.wait_for(started.wait(), 2)
            tasks = [asyncio.create_task(scheduler.refresh_now(label))
                     for label in ("Manual", "Settings", "Settings")]
            await asyncio.sleep(0)
            self.assertEqual(labels, ["Manual"])
            finish.set()
            await asyncio.gather(first, *tasks)
        self.assertEqual(labels, ["Manual", "Settings"])

    async def test_independent_refresh_stages_overlap(self):
        barrier = asyncio.Barrier(3)
        completed = []

        async def stage():
            await asyncio.wait_for(barrier.wait(), 2)
            completed.append("fetch")

        with (
            patch.object(scheduler, "refresh_calendar", stage),
            patch.object(scheduler, "refresh_weather", stage),
            patch.object(scheduler, "_refresh_digest", stage),
            patch.object(scheduler, "write_page", side_effect=lambda: completed.append("build")),
        ):
            await scheduler._run_once()
        self.assertEqual(completed, ["fetch"] * 3 + ["build"])

    async def test_curation_reuse_and_invalidation(self):
        stories = [{"category": "World", "url": "one", "headline": "News", "lede": "old"}]
        with (
            patch.object(news_curator, "get_news_curation_enabled", return_value=True),
            patch.object(news_curator, "REFRESH_INTERVAL", 900),
            patch.object(news_curator, "load_news", return_value=stories),
            patch.object(news_curator, "_apply_selections", return_value=0) as apply,
            patch.object(news_curator, "_get_curation_prompt", return_value="prompt") as prompt,
            patch.object(news_curator, "_load_cache") as cache,
        ):
            key = news_curator._input_hash(stories)
            cache.return_value = dict(input_hash=key, selections={"one": "yes"},
                                      curated_at=(datetime.now(timezone.utc) - timedelta(minutes=16)).isoformat())
            await news_curator.curate_news()
            apply.assert_called_once_with(stories, {"one": "yes"})
            prompt.return_value = "updated"
            self.assertNotEqual(key, news_curator._input_hash(stories))
            prompt.return_value = "prompt"
            stories[0]["lede"] = "new"
            self.assertNotEqual(key, news_curator._input_hash(stories))

    async def test_cluster_bound_and_order(self):
        stories = [{"category": "A", "url": str(i)} for i in range(10)]
        groups = [stories[i:i+2] for i in range(0, len(stories), 2)]
        active = peak = 0

        async def synthesize(group, cache):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            active -= 1
            return group[0]

        with (
            patch.object(news_clusterer, "NEWS_FILE", self.directory / "news.json"),
            patch.object(news_clusterer, "CLUSTER_CACHE_FILE", self.directory / "clusters.json"),
            patch.object(news_clusterer, "AI_SUMMARY_ENABLED", True),
            patch.object(news_clusterer, "load_news", return_value=stories),
            patch.object(news_clusterer, "_detect_clusters", return_value=groups),
            patch.object(news_clusterer, "_synthesize_cluster", side_effect=synthesize),
        ):
            self.assertEqual(await news_clusterer.cluster_news(), 5)
            with patch.object(news, "NEWS_FILE", news_clusterer.NEWS_FILE):
                self.assertEqual(news.load_news(), stories[::2])
        self.assertEqual(peak, 3)
