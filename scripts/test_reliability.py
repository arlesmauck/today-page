"""Offline tests of briefing selection, publication and article delivery."""
import json
import sys
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import httpx

from src.llm import call_llm
from src import ai_summarizer as ai, builder, morning_briefer as briefing, news, news_clusterer, scheduler, server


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
            self.assertIsNone(selected)

    async def test_briefing_recovers_from_malformed_ranking(self):
        with patch.object(briefing, "_llm_call", side_effect=[
            "invalid", '```json{"selected":["7", "1", "7"]}```', "[1] First.\n[2] Second."
        ]) as llm:
            self.assertEqual(await briefing.generate_briefing(), "First. Second.")
            self.assertEqual(llm.await_count, 3)
            for call in llm.await_args_list:
                self.assertGreaterEqual(call.kwargs["max_tokens"], 2048)
        self.assertEqual(briefing.current_briefing(self.stories)["selected_urls"],
                         [self.stories[1]["url"], self.stories[0]["url"]])
        self.assertIn("Also worth reading", builder.build_page())

    async def test_truncation_recovery_through_rendered_page(self):
        provider = AsyncMock(side_effect=[
            completion("length", "[1]"), completion("stop", "[2]"),
            completion("length", "[1] Incomplete"), completion("stop", "[1] Verified story."),
        ])
        with patch.dict(sys.modules, {"litellm": SimpleNamespace(acompletion=provider)}):
            await briefing.generate_briefing()
        page = builder.build_page()
        self.assertIn("Verified story.", page)
        self.assertNotIn("Incomplete", page)
        self.assertIn('class="brief-ref"', page)
        self.assertEqual(briefing.current_briefing(self.stories)["selected_urls"],
                         [self.stories[6]["url"]])

    async def test_empty_ranking_does_not_invent_picks(self):
        with patch.object(briefing, "_llm_call", return_value="[]") as llm:
            self.assertIsNone(await briefing.generate_briefing())
            llm.assert_awaited_once()
        self.assertFalse(briefing.current_briefing(self.stories))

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

    async def test_local_publishers_and_search_fallback(self):
        location = "Denver, CO"
        with (
            patch.object(news, "get_location_name", return_value=location),
            patch.object(news, "effective_categories", return_value=["Local"]) as categories,
            patch.object(news, "_direct_feeds", return_value=[]) as direct,
            patch.object(news, "get_stories_per_category", return_value=2),
            patch.dict(news._feed_text, clear=True),
            patch.object(news, "_fetch_feed") as fetch,
        ):
            feeds = news._load_feeds()
            self.assertEqual(len(feeds), 3)
            self.assertEqual(feeds[-1], ("Local", news._auto_local_url(location)))
            fetch.side_effect = [[story("Local", i) for i in range(4)], [story("Local", 5)]]
            result = await news.refresh_news()
            self.assertEqual([s["headline"] for s in result], ["Local 0", "Local 5", "Local 1", "Local 2"])
            self.assertEqual(fetch.await_count, 2)
            fetch.side_effect = [[], [], [story("Local", 6)]]
            self.assertEqual(await news.refresh_news(), [story("Local", 6)])
            categories.return_value = []
            self.assertEqual(news._load_feeds(), [])
            categories.return_value = ["Local"]
            direct.return_value = [("Local", "https://example.org/feed")]
            self.assertEqual(news._load_feeds(), direct.return_value)

    async def test_distinct_source_links_survive_cache_and_model_failure(self):
        cluster = [dict(story("World", i), source=name)
                   for i, name in enumerate(["Denverite", " DENVERITE ", "The Colorado Sun"])]
        cache = {}
        with patch("src.llm.call_llm", side_effect=["Combined", RuntimeError("offline")]) as model:
            first = await news_clusterer._synthesize_cluster(cluster, cache)
            cached = await news_clusterer._synthesize_cluster(cluster, cache)
            fallback = await news_clusterer._synthesize_cluster(cluster, {})
            self.assertEqual(model.await_count, 2)
        for result in (first, cached, fallback):
            self.assertEqual([p["name"] for p in result["publishers"]], ["Denverite", "The Colorado Sun"])
        news.NEWS_FILE.write_text(json.dumps([first, story("World", 8)]))
        page = builder.build_page()
        self.assertEqual(page.count("<summary>2 sources</summary>"), 1)
        self.assertIn('href="https://example.org/World/2"', page)
        self.assertIn('id="headlines-only"', page)

    async def test_background_brief_and_limit_feedback(self):
        with (
            patch.object(ai, "CONTEXT_ENABLED", True),
            patch.object(ai, "get_context_max_per_refresh", return_value=1),
            patch.object(ai, "_fetch_article_text", return_value=("Full story " * 50, True)),
            patch.object(ai, "_call_llm", return_value=("Article summary", "Details")),
            patch("src.llm.call_llm", return_value="Background") as model,
        ):
            first = await ai.summarize_on_demand("one", "Headline", "")
            self.assertEqual(first["context"], "Background")
            self.assertIn("Article summary", model.await_args.args[1])
            second = await ai.summarize_on_demand("two", "Headline", "")
            self.assertEqual(second["context_status"], "limit_reached")
            self.assertEqual(second["detail"], "Details")
            cached = await ai.summarize_on_demand("one", "Headline", "")
            self.assertEqual(cached["context"], "Background")
            model.assert_awaited_once()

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

def completion(reason, content):
    choice = SimpleNamespace(finish_reason=reason, message=SimpleNamespace(content=content))
    return SimpleNamespace(choices=[choice])


class TruncationTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.provider = AsyncMock()
        self.enterContext(patch.dict(sys.modules, {"litellm": SimpleNamespace(acompletion=self.provider)}))

    async def test_truncated_ranking_retries_and_discards_partial_ids(self):
        self.provider.side_effect = [completion("length", "[1]"), completion("stop", "[2]")]
        stories = [story("World", 1), story("World", 2)]
        self.assertEqual(await briefing._select_stories(stories), stories[1:])
        self.assertEqual([c.kwargs["max_tokens"] for c in self.provider.await_args_list], [4096, 8192])

    async def test_repeated_truncation_stops_after_one_retry(self):
        self.provider.return_value = completion("max_tokens", "incomplete")
        with self.assertRaisesRegex(ValueError, "truncated at max_tokens=8192"):
            await call_llm("system", "user", max_tokens=4096)
        self.assertEqual(self.provider.await_count, 2)

    async def test_background_respects_call_cap_on_truncation(self):
        self.provider.return_value = completion("length", "incomplete")
        self.assertIsNone(await ai._call_context_llm("Headline"))
        self.provider.assert_awaited_once()

    async def test_curation_and_clustering_allow_reasoning_tokens(self):
        from src import news_clusterer, news_curator
        self.provider.side_effect = [completion("stop", "{}"), completion("stop", "Complete.")]
        await news_curator._call_curation_llm("Candidates")
        merged = await news_clusterer._synthesize_cluster([story("World", i) for i in range(2)], {})
        self.assertEqual(merged["lede"], "Complete.")
        self.assertEqual([c.kwargs["max_tokens"] for c in self.provider.await_args_list], [8192, 4096])
