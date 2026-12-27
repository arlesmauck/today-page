"""Background scheduler that refreshes data on an interval."""
import asyncio
import logging
import os
from time import perf_counter

from src.config import REFRESH_INTERVAL, AI_SUMMARY_ENABLED, BRIEFING_PRELOAD
from src.app_settings import get_news_curation_enabled
from src.ai_summarizer import reset_context_budget
from src.fetcher import refresh_weather
from src.calendar import refresh_calendar
from src.news import refresh_news
from src.builder import write_page

_log_level = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, _log_level, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
# trafilatura logs expected failures at WARNING — suppress since we handle them ourselves
logging.getLogger("trafilatura").setLevel(logging.ERROR)
logging.getLogger("trafilatura.core").setLevel(logging.ERROR)
# LiteLLM logs cost-tracking failures at DEBUG for models not in its pricing database
# These are harmless (cost defaults to None) but very chatty at DEBUG log level
logging.getLogger("LiteLLM").setLevel(logging.WARNING)
logging.getLogger("litellm").setLevel(logging.WARNING)
logger = logging.getLogger("scheduler")


async def _run_once(label: str = "") -> None:
    """Execute one full refresh cycle."""
    prefix = f"{label} " if label else ""

    reset_context_budget()
    started = perf_counter()

    async def run_stage(name, operation):
        stage_start = perf_counter()
        try:
            await operation()
            logger.info("%s%s complete in %.2fs", prefix, name, perf_counter() - stage_start)
        except Exception as e:
            logger.error("%s%s failed: %s", prefix, name, e)

    await asyncio.gather(
        run_stage("weather", refresh_weather),
        run_stage("calendar", refresh_calendar),
        run_stage("news", _refresh_digest),
    )
    try:
        write_page()
        logger.info("%spage rebuilt in %.2fs total", prefix, perf_counter() - started)
        if AI_SUMMARY_ENABLED and BRIEFING_PRELOAD:
            _start_preload()
    except Exception as e:
        logger.error("%spage build failed: %s", prefix, e)


_preload_task: asyncio.Task | None = None


def _start_preload():
    """Warm the click cache after publishing. Never delay the page for speculative calls."""
    global _preload_task
    if _preload_task is None or _preload_task.done():
        _preload_task = asyncio.create_task(_preload_briefing())


async def _preload_briefing():
    from src.ai_summarizer import prepare_cards, summarize_on_demand
    from src.morning_briefer import current_briefing
    from src.news import load_news

    stories = load_news()
    urls = current_briefing(stories).get("selected_urls", [])
    prepare_cards(stories)
    cards = {story["url"]: story for story in stories if story.get("url")}
    eligible = [cards[url] for url in urls if url in cards and not cards[url].get("link_only")]
    for story in eligible[:BRIEFING_PRELOAD]:
        if story.get("summary_detail"):
            continue
        try:
            await summarize_on_demand(story["url"], story["headline"], story.get("lede", ""),
                                      include_context=False)
        except Exception as exc:
            logger.warning("Summary preload failed: %s", type(exc).__name__)


async def _refresh_digest() -> None:
    """Keep dependent news stages ordered while other feeds load."""
    await refresh_news()
    if get_news_curation_enabled():
        try:
            from src.news_curator import curate_news
            unselected = await curate_news()
            logger.info("news curation complete — %d stories set aside", unselected)
        except Exception as e:
            logger.error("news curation failed — showing all stories: %s", e)

    if AI_SUMMARY_ENABLED:
        try:
            from src.news_clusterer import cluster_news
            merged = await cluster_news()
            logger.info("clustering complete — %d stories merged", merged)
        except Exception as e:
            logger.error("clustering failed: %s", e)

        try:
            from src.morning_briefer import generate_briefing
            briefing = await generate_briefing()
            if briefing:
                logger.info("morning briefing generated (%d chars)", len(briefing))
        except Exception as e:
            logger.error("morning briefing failed: %s", e)


_refresh_task: asyncio.Task | None = None
_pending_settings = False


async def _drain_refreshes(label: str) -> None:
    global _pending_settings
    while True:
        _pending_settings = False
        await _run_once(label)
        if not _pending_settings:
            return
        label = "Settings"


async def refresh_now(label: str = "Manual") -> None:
    """Share overlapping cycles. Settings saved mid-cycle need one fresh pass."""
    global _refresh_task, _pending_settings
    if _refresh_task is None or _refresh_task.done():
        _refresh_task = asyncio.create_task(_drain_refreshes(label))
    elif label == "Settings":
        _pending_settings = True
    await asyncio.shield(_refresh_task)


async def run_scheduler():
    """Run the refresh loop forever."""
    logger.info("Starting scheduler with %d-second interval", REFRESH_INTERVAL)
    await refresh_now("Initial")
    while True:
        await asyncio.sleep(REFRESH_INTERVAL)
        await refresh_now("")
