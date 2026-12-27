"""Offline tests of briefing selection, publication and article delivery."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx

from src import ai_summarizer as ai, builder, morning_briefer as briefing, news, scheduler, server


def story(cat, i):
    return {"headline": f"{cat} {i}", "category": cat, "source": "Publisher",
            "lede": "Reported facts", "url": f"https://example.org/{cat}/{i}"}


class ReliabilityTests(IsolatedAsyncioTestCase):
    def setUp(self):
        path = Path(self.enterContext(TemporaryDirectory()))
        for module in (briefing, builder, ai, server):
            self.enterContext(patch.object(module, "AI_SUMMARY_ENABLED", True))
        self.enterContext(patch.object(ai, "CACHE_FILE", path / "summary.json"))
        self.enterContext(patch.object(ai, "PROMPTS_FILE", path / "prompts.json"))
        self.enterContext(patch.object(ai, "_context_calls", 0))
        self.enterContext(patch.object(news, "NEWS_FILE", path / "news.json"))
        self.enterContext(patch.object(briefing, "BRIEFING_FILE", path / "briefing.json"))
        self.enterContext(patch.object(briefing, "_MAX_CANDIDATES", 15))
        self.stories = [story(cat, i) for cat in ("World", "Tech", "Science", "Health", "US", "Local")
                        for i in range(6)]
        news.NEWS_FILE.write_text(json.dumps(self.stories))

    async def test_balanced_pool_and_failed_ranking(self):
        pool = briefing._candidates([self.stories[0], *self.stories])
        self.assertEqual(len(pool), 15)
        self.assertEqual(len(set(s["url"] for s in pool)), 15)
        self.assertEqual([s["category"] for s in pool[:6]],
                         ["World", "Tech", "Science", "Health", "US", "Local"])
        with patch.object(briefing, "_llm_call", return_value="oops"):
            selected = await briefing._select_stories(pool)
            self.assertEqual(selected, [])

    async def test_top_five_can_all_be_world(self):
        with patch.object(briefing, "_MAX_CANDIDATES", 60), patch.object(
            briefing, "_llm_call", side_effect=["[1,7,13,19,25]", "\n".join(
                f"[{i}] Item {i}." for i in range(1, 6))]
        ):
            await briefing.generate_briefing()
            cache = briefing.current_briefing(self.stories)
            self.assertEqual(cache["selected_urls"], [s["url"] for s in self.stories[:5]])
            html = builder.build_page()
            self.assertEqual(html.count('class="brief-ref"'), 5)
            self.assertEqual(html.count('class="story-card"'), 36)
            self.assertEqual(html.count('data-brief="'), 5)
            self.assertIn('data-additional>Also worth reading', html)

    async def test_no_unverified_references_or_empty_extra_tab(self):
        news.NEWS_FILE.write_text(json.dumps(self.stories[:2]))
        with patch.object(briefing, "_llm_call", side_effect=["[1,2]", "Plain prose."]):
            await briefing.generate_briefing()
            html = builder.build_page()
            self.assertIn("Plain prose.", html)
            self.assertNotIn('class="brief-ref"', html)
            self.assertNotIn('data-additional>Also worth reading', html)

    async def test_selection_validation(self):
        with patch.object(briefing, "_llm_call", return_value="[true, 2, 2, 0, 99, 3, 4, 5, 6, 7]") as llm:
            self.assertEqual(await briefing._select_stories(self.stories), self.stories[1:6])
            llm.return_value = "[]"
            self.assertEqual(await briefing._select_stories(self.stories), [])

    async def test_stale_briefing_suppressed_after_outage(self):
        with patch.object(briefing, "_llm_call", side_effect=["[1,2]", "OLD BRIEF", None, None]) as llm:
            await briefing.generate_briefing()
            self.assertIn("OLD BRIEF", builder.build_page())
            self.assertEqual(await briefing.generate_briefing(), "OLD BRIEF")
            self.assertEqual(llm.await_count, 2)
            self.stories[0]["lede"] = "Corrected facts"
            news.NEWS_FILE.write_text(json.dumps(self.stories))
            self.assertIsNone(await briefing.generate_briefing())
            self.assertNotIn("OLD BRIEF", builder.build_page())

    async def test_prompt_and_day_invalidate(self):
        with patch.object(briefing, "_llm_call", side_effect=["[1]", "Brief"]):
            await briefing.generate_briefing()
        with patch.object(briefing, "_get_selection_prompt", return_value="Changed"):
            self.assertFalse(briefing.current_briefing(self.stories))
        with patch.object(briefing, "datetime") as dt:
            dt.now.return_value.date.return_value.isoformat.return_value = "2099-01-01"
            self.assertFalse(briefing.current_briefing(self.stories))

    async def test_preload_and_lazy_context(self):
        with (
            patch.object(scheduler, "BRIEFING_PRELOAD", 1),
            patch.object(briefing, "_llm_call", side_effect=["[1,2]", "Brief"]),
            patch.object(ai, "_fetch_article_text", return_value=("article " * 30, True)),
            patch.object(ai, "_call_llm", return_value=("Brief", "Detailed answer")) as model,
            patch.object(ai, "CONTEXT_ENABLED", True),
            patch.object(ai, "get_context_max_per_refresh", return_value=2),
            patch.object(ai, "_call_context_llm", return_value="History") as context,
        ):
            await briefing.generate_briefing()
            await scheduler._preload_briefing()
            self.assertIn('data-summary-detail="Detailed answer"', builder.build_page())
            params = {k: self.stories[0][k] for k in ("url", "headline", "lede")}
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),
                                         base_url="http://test") as client:
                response = await client.get("/api/story/summarize", params=dict(params, include_context=False))
                self.assertEqual(response.json()["detail"], "Detailed answer")
                context.assert_not_awaited()
                for _ in range(2):
                    response = await client.get("/api/story/summarize", params=params)
                    self.assertEqual(response.json()["context"], "History")
                model.assert_awaited_once()
                context.assert_awaited_once()
            await ai.summarize_on_demand(**dict(params, lede="Correction"), include_context=False)
            self.assertEqual(model.await_count, 2)
            self.assertNotIn('data-summary-detail="Detailed answer"', builder.build_page())

    async def test_unusable_local_source_and_excerpt(self):
        local = story("Local", 1)
        local["url"] = "https://news.google.com/rss/articles/example"
        news.NEWS_FILE.write_text(json.dumps([local]))
        html = builder.build_page()
        self.assertIn("Read original", html)
        self.assertNotIn('onclick="fetchSummary(this)"', html)
        with (
            patch.object(ai, "_fetch_article_text", return_value=(None, False)),
            patch.object(ai, "_call_llm", return_value=("Brief", "Detail")) as model,
        ):
            result = await ai.summarize_on_demand(local["url"], "Title", "Short")
            self.assertEqual(result["error"], "insufficient_text")
            model.assert_not_awaited()
            result = await ai.summarize_on_demand(local["url"], "Title", "Known facts " * 20)
            self.assertEqual(result["ai_source"], "rss_lede")

    async def test_publisher_body_skips_article_download(self):
        url = "https://example.org/local"
        body = "Reported article text. " * 50
        rss = f"""<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
        <channel><title>Local</title><item><title>Headline</title><link>{url}</link>
        <content:encoded><![CDATA[<p>{body}</p>]]></content:encoded></item></channel></rss>"""
        with (
            patch.dict(news._feed_text, clear=True),
            patch.object(news, "_load_feeds", return_value=[("Local", url)]),
            patch.object(httpx.AsyncClient, "get", return_value=httpx.Response(
                200, text=rss, request=httpx.Request("GET", url))),
            patch.object(ai, "_fetch_article_text") as download,
            patch.object(ai, "_call_llm", return_value=("Brief", "Detail")) as model,
        ):
            await news.refresh_news()
            self.assertNotIn("_body", news.load_news()[0])
            await ai.summarize_on_demand(url, "Headline", "", include_context=False)
            model.assert_awaited_once_with("Headline", body.strip())
            download.assert_not_awaited()
