"""AI-powered news summarization with article fetching and caching."""
import asyncio
import hashlib
import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone

import httpx

from src.config import AI_MODEL, AI_SUMMARY_ENABLED, CONTEXT_MODEL, CONTEXT_ENABLED, CONTEXT_API_KEY, MAX_ARTICLE_CHARS, DATA_DIR
from src.app_settings import get_context_max_per_refresh
from src.news import NEWS_FILE, feed_article


logger = logging.getLogger("ai_summarizer")

CACHE_FILE = DATA_DIR / "news_ai_cache.json"
CACHE_TTL_DAYS = 7
ARTICLE_FETCH_TIMEOUT = 15.0
MAX_CONCURRENT_LLM_CALLS = 5
_summary_slots = asyncio.Semaphore(MAX_CONCURRENT_LLM_CALLS)
_pending: dict[tuple, asyncio.Task] = {}
_context_pending: dict[tuple, asyncio.Task] = {}
_cache_lock = threading.Lock()
_context_calls = 0


def reset_context_budget() -> None:
    """Start a new allowance for both clicks and batch work."""
    global _context_calls
    _context_calls = 0


def _reserve_context() -> bool:
    # Runs entirely on the server event loop, before awaiting the model.
    global _context_calls
    limit = get_context_max_per_refresh()
    if limit and _context_calls >= limit:
        return False
    _context_calls += 1
    return True


SYSTEM_PROMPT = """You are a calm, neutral news editor writing for a personal daily briefing. \
Summarize news articles at two levels of detail for a reader who wants facts and context \
without emotional manipulation.

Rules for all summaries:
- Use only facts present in the article. Do not speculate and do not add outside information.
- Lead with what happened and why it matters — not with the article's framing or its opening anecdote.
- Strip the packaging: ignore headline hype, curiosity gaps, and teaser structure. If the \
article never delivers what its headline promised, say plainly what it does and does not establish.
- Prefer specifics — names, numbers, dates, official actions — over adjectives.
- Avoid sensational, emotional, or urgency-framing language \
("shocking", "alarming", "breaking", "slams", "you won't believe").
- Attribute contested claims to whoever made them, and separate what is confirmed from what \
is alleged, projected, or anonymously sourced.
- Do not editorialize. Do not evaluate whether news is good or bad.
- Write in plain declarative sentences at an 8th-grade reading level.
- If the article is primarily opinion, analysis, a press release, or sponsored content, note \
  that in one phrase up front ("In an opinion piece, ...").
- If the article is thin — mostly reaction, speculation, or a restatement of other coverage — \
  say so in the DETAIL rather than padding it out.
- Make the DETAIL as long as needed to fully explain the story's material facts and context, \
  then stop. Do not pad it to reach a target length.

Output format — respond with exactly this structure, nothing else:
BRIEF: [1-2 sentences: the core fact of what happened]
DETAIL: [a complete, appropriately detailed account of what happened, who is involved, \
relevant background context, and any significant differing perspectives or implications]"""

CONTEXT_SYSTEM_PROMPT = (
    "You are a reference editor. Write one paragraph of essential background "
    "for a reader encountering this news story for the first time. Cover: who the key "
    "players are, the relevant history, and why this topic matters. Use only "
    "well-established, verifiable facts — where something is genuinely disputed, say that "
    "it is disputed rather than picking a side. Do not re-report today's news itself, do "
    "not speculate about what happens next, and do not editorialize. Be neutral and "
    "concise: one paragraph, no lists or headers."
)

PROMPTS_FILE = DATA_DIR / "prompts.json"


def _load_prompts() -> dict[str, str]:
    """Return active prompts, falling back to hardcoded defaults if file missing or invalid."""
    from src.morning_briefer import DEFAULT_BRIEFING_PROMPT, DEFAULT_SELECTION_PROMPT
    from src.news_curator import DEFAULT_CURATION_PROMPT
    defaults = {
        "summary_prompt": SYSTEM_PROMPT,
        "context_prompt": CONTEXT_SYSTEM_PROMPT,
        "briefing_prompt": DEFAULT_BRIEFING_PROMPT,
        "selection_prompt": DEFAULT_SELECTION_PROMPT,
        "curation_prompt": DEFAULT_CURATION_PROMPT,
    }
    if PROMPTS_FILE.exists():
        try:
            data = json.loads(PROMPTS_FILE.read_text())
            return {key: data.get(key) or default for key, default in defaults.items()}
        except (json.JSONDecodeError, OSError):
            logger.warning("prompts.json unreadable — using defaults")
    return defaults


def _load_cache() -> dict:
    """Read cache, prune expired entries, and return dict keyed by URL."""
    if not CACHE_FILE.exists():
        return {}
    try:
        raw = json.loads(CACHE_FILE.read_text())
    except (json.JSONDecodeError, OSError):
        logger.warning("Cache file unreadable — starting fresh")
        return {}
    if not isinstance(raw, dict):
        logger.warning("Cache file did not contain an object — starting fresh")
        return {}

    cutoff = datetime.now(timezone.utc) - timedelta(days=CACHE_TTL_DAYS)
    pruned = {}
    for url, entry in raw.items():
        if not isinstance(entry, dict):
            continue
        try:
            cached_at = datetime.fromisoformat(entry["cached_at"])
            if cached_at.tzinfo is None:
                cached_at = cached_at.replace(tzinfo=timezone.utc)
        except (KeyError, TypeError, ValueError):
            logger.debug("Skipping malformed cache entry for %s", url)
            continue
        if entry.get("ai_source") == "rss_lede" and cached_at < datetime.now(timezone.utc) - timedelta(hours=1):
            continue
        if cached_at > cutoff:
            pruned[url] = entry
    expired = len(raw) - len(pruned)
    if expired:
        logger.debug("Pruned %d expired cache entries", expired)
    return pruned


def _merge_cache(updates: dict, *, expected_revision=None) -> None:
    """Merge only new entries with the latest snapshot, then publish atomically."""
    if not updates:
        return
    with _cache_lock:
        cache = _load_cache()
        if expected_revision is None:
            cache.update(updates)
        else:
            for url, fields in updates.items():
                if cache.get(url, {}).get("revision") != expected_revision:
                    return
                cache[url].update(fields)
        temp = CACHE_FILE.with_suffix(".json.tmp")
        try:
            temp.write_text(json.dumps(cache, ensure_ascii=False))
            temp.replace(CACHE_FILE)
        finally:
            temp.unlink(missing_ok=True)


def _cached_summary(entry: dict) -> dict | None:
    """Normalize a cached summary, tolerating entries from older cache formats."""
    if not isinstance(entry, dict):
        return None
    brief = entry.get("summary_brief") or entry.get("brief")
    detail = entry.get("summary_detail") or entry.get("detail")
    if not brief or not detail:
        return None
    return {
        "brief": brief,
        "detail": detail,
        "accessible": bool(entry.get("accessible")),
        "ai_source": entry.get("ai_source", "cache"),
        "context": entry.get("summary_context") or entry.get("context"),
    }


def _revision(url, headline, lede, prompts):
    inputs = [headline, lede, feed_article(url, headline), AI_MODEL, MAX_ARTICLE_CHARS, prompts["summary_prompt"]]
    return hashlib.sha256(json.dumps(inputs).encode()).hexdigest()


def _context_revision(prompts):
    return hashlib.sha256(json.dumps([2, CONTEXT_MODEL, prompts["context_prompt"]]).encode()).hexdigest()


def prepare_cards(stories):
    """Embed valid cached detail in the static page for instant expansion."""
    cache = _load_cache()
    prompts = _load_prompts()
    for story in stories:
        url = story.get("url", "")
        headline = story.get("headline", "")
        lede = story.get("lede", "")
        entry = cache.get(url, {})
        for key in ("summary_brief", "summary_detail", "summary_context"):
            story.pop(key, None)
        cached = _cached_summary(entry)
        if cached and entry.get("revision") == _revision(url, headline, lede, prompts):
            story.update(summary_brief=cached["brief"], summary_detail=cached["detail"],
                         ai_source=entry.get("ai_source"))
            if entry.get("context_revision") == _context_revision(prompts):
                story["summary_context"] = entry.get("summary_context")
        elif (url.startswith("https://news.google.com/rss/articles/") and not feed_article(url, headline)
              and len(lede) <= len(headline) + 50):
            story["link_only"] = True


async def _fetch_article_text(
    client: httpx.AsyncClient, url: str
) -> tuple[str | None, bool]:
    """Fetch and extract main article text. Returns (text, accessible)."""
    import trafilatura

    logger.debug("Fetching article: %s", url)
    try:
        resp = await client.get(url, follow_redirects=True, timeout=ARTICLE_FETCH_TIMEOUT)
        resp.raise_for_status()
        text = await asyncio.to_thread(trafilatura.extract, resp.text)
        if text:
            logger.debug("Article fetched: %d chars from %s", len(text), url)
            return text[:MAX_ARTICLE_CHARS], True
        logger.debug("No extractable content (likely paywalled): %s", url)
        return None, False
    except Exception as e:
        logger.debug("Article fetch failed for %s: %s", url, e)
        return None, False


def _parse_llm_response(text: str) -> tuple[str, str] | None:
    """Parse BRIEF/DETAIL from LLM output. Tolerates varied formatting."""
    import re
    # Normalize line endings and strip markdown bold around labels
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\*\*\s*(BRIEF|DETAIL)\s*:\s*\*\*", r"\1:", text, flags=re.IGNORECASE)
    # Split on DETAIL: regardless of casing or whether a newline precedes it.
    parts = re.split(r"\n?\s*DETAIL\s*:\s*", text, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) == 2:
        brief = re.sub(r"^\s*BRIEF\s*:\s*", "", parts[0], flags=re.IGNORECASE).strip()
        detail = parts[1].strip()
        if brief and detail:
            return brief, detail
    logger.warning("LLM response did not match expected format. Raw output: %r", text[:200])
    return None


async def _call_llm(headline: str, article_text: str) -> tuple[str, str] | None:
    """Call the configured LLM and parse the BRIEF/DETAIL response."""
    from src.llm import call_llm
    try:
        text = await call_llm(
            _load_prompts()["summary_prompt"],
            f"Headline: {headline}\n\nArticle:\n{article_text}",
            # Generous safety ceiling; the prompt tells the model to stop when complete.
            max_tokens=4096,
        )
        result = _parse_llm_response(text)
        if result:
            logger.debug("LLM summarized: %r", headline[:60])
        return result
    except Exception as e:
        logger.error("LLM call failed for %r: %s", headline[:60], e)
        return None


async def _call_context_llm(headline: str, brief: str = "") -> str | None:
    """Call CONTEXT_MODEL (e.g. Perplexity sonar) for web-searched background on a headline."""
    from src.llm import call_llm
    try:
        text = await call_llm(
            _load_prompts()["context_prompt"],
            f"News headline: {headline}\nArticle brief for disambiguation: {brief}",
            model=CONTEXT_MODEL,
            max_tokens=4096,
            retry_truncated=False,  # Respect the per-refresh background call cap.
            api_key=CONTEXT_API_KEY or None,
        )
        logger.debug("Context LLM responded for %r", headline[:60])
        return text
    except Exception as e:
        logger.warning("Context LLM call failed for %r: %s", headline[:60], e)
        return None


async def _summarize_one(
    http_client: httpx.AsyncClient,
    story: dict,
    cache: dict,
    *,
    include_context: bool = True,
) -> dict:
    """Enrich a single story with AI summaries. Reads/writes cache in-place."""
    url = story.get("url", "")
    headline = story.get("headline", "")

    prompts = _load_prompts()
    revision = _revision(url, headline, story.get("lede", ""), prompts)
    if url and cache.get(url, {}).get("revision") == revision:
        logger.debug("Cache hit: %r", headline[:60])
        cached = _cached_summary(cache[url])
        if cached:
            enriched = {
                **story,
                "summary_brief": cached["brief"],
                "summary_detail": cached["detail"],
                "accessible": cached["accessible"],
                "ai_source": cached["ai_source"],
            }
            if cached.get("context") and cache[url].get("context_revision") == _context_revision(prompts):
                enriched["summary_context"] = cached["context"]
            return enriched
        logger.debug("Ignoring incomplete cache entry: %r", headline[:60])

    logger.debug("Cache miss — fetching article: %r", headline[:60])

    # Fetch full article text
    article_text = feed_article(url, headline)
    if article_text:
        accessible = True
    else:
        article_text, accessible = await _fetch_article_text(http_client, url)
    ai_source = "full_article" if article_text else "rss_lede"
    input_text = article_text or story.get("lede", story.get("headline", ""))

    # Skip the LLM if we have nothing beyond the headline — but keep the story.
    has_content = input_text and len(input_text) > len(headline) + 50
    if not has_content:
        logger.debug("No article content — keeping story without AI summary: %r", headline[:60])
        return {**story, "accessible": accessible, "error": "insufficient_text"}

    if not article_text:
        logger.debug("Using RSS lede as LLM input for: %r", headline[:60])

    result = await _call_llm(headline, input_text)
    if not result:
        logger.warning("LLM failed — keeping story without AI summary: %r", headline[:60])
        return {**story, "accessible": accessible}

    brief, detail = result

    # Optional: call context model for background paragraph.
    # Skip for lede-only stories (article not accessible) — lower value, not worth the cost.
    # Skip if the per-refresh context budget is exhausted.
    context: str | None = None
    if include_context and CONTEXT_ENABLED and ai_source == "full_article":
        if _reserve_context():
            context = await _call_context_llm(headline, brief)
        else:
            logger.debug("Context budget exhausted — skipping for %r", headline[:60])

    # Update cache
    if url:
        cache[url] = {
            "summary_brief": brief,
            "summary_detail": detail,
            "accessible": accessible,
            "ai_source": ai_source,
            "revision": revision,
            "cached_at": datetime.now(timezone.utc).isoformat(),
        }
        if context:
            cache[url]["summary_context"] = context
            cache[url]["context_revision"] = _context_revision(prompts)

    enriched = {**story, "summary_brief": brief, "accessible": accessible, "ai_source": ai_source}
    if detail:
        enriched["summary_detail"] = detail
    if context:
        enriched["summary_context"] = context
    return enriched


async def enrich_stories_with_ai(stories: list[dict]) -> list[dict]:
    """
    Add AI summaries to stories, using cache to avoid redundant API calls.
    Rewrites news.json with enriched stories. Returns enriched list.
    No-op if AI_SUMMARY_ENABLED is False.
    """
    if not AI_SUMMARY_ENABLED or not stories:
        return stories

    cache = await asyncio.to_thread(_load_cache)
    original_cache = cache.copy()

    async def _with_limit(http_client, story, cache):
        async with _summary_slots:
            return await _summarize_one(http_client, story, cache)

    async with httpx.AsyncClient(
        timeout=ARTICLE_FETCH_TIMEOUT,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        },
    ) as http_client:
        results = await asyncio.gather(
            *[_with_limit(http_client, story, cache) for story in stories],
            return_exceptions=True,
        )

    enriched_stories = []
    failed = 0
    for original, result in zip(stories, results):
        if isinstance(result, Exception):
            logger.error(
                "Summarization failed for %r: %s",
                original.get("headline", "?")[:60], result,
            )
            enriched_stories.append(original)
            failed += 1
        else:
            enriched_stories.append(result)

    with_ai = sum(1 for s in enriched_stories if s.get("summary_brief"))
    logger.info("Enrichment complete: %d/%d summarized, %d errors", with_ai, len(stories), failed)
    updates = {url: entry for url, entry in cache.items() if entry is not original_cache.get(url)}
    await asyncio.to_thread(_merge_cache, updates)
    NEWS_FILE.write_text(json.dumps(enriched_stories, indent=2, ensure_ascii=False))
    return enriched_stories


async def summarize_on_demand(url: str, headline: str, lede: str, *, include_context=True) -> dict:
    """
    Fetch and summarize a single story on demand (called when user clicks a button).
    Cache-first: returns cached result immediately if available.
    Returns dict with keys: brief, detail, context (optional), accessible, ai_source.
    """
    if not AI_SUMMARY_ENABLED:
        return {}

    prompts = _load_prompts()
    key = (url, _revision(url, headline, lede, prompts))
    task = _pending.get(key)
    if task is None:
        task = asyncio.create_task(_get_summary(url, headline, lede))
        _pending[key] = task
        task.add_done_callback(lambda _: _pending.pop(key, None))
    result = await asyncio.shield(task)
    if (include_context and CONTEXT_ENABLED and result.get("ai_source") == "full_article"
            and not result.get("context")):
        context_key = (*key, _context_revision(prompts))
        task = _context_pending.get(context_key)
        if task is None:
            task = asyncio.create_task(_add_context(context_key, headline, result["brief"]))
            _context_pending[context_key] = task
            task.add_done_callback(lambda _: _context_pending.pop(context_key, None))
        context, status = await asyncio.shield(task)
        if status:
            return {**result, "context_status": status}
        if context:
            return {**result, "context": context}
    return result


async def _add_context(key, headline, brief):
    url, revision, context_revision = key
    async with _summary_slots:
        if not _reserve_context():
            return None, "limit_reached"
        context = await _call_context_llm(headline, brief)
    if context:
        await asyncio.to_thread(_merge_cache, {
            url: {"summary_context": context, "context_revision": context_revision}
        }, expected_revision=revision)
    return context, None if context else "unavailable"


async def _get_summary(url: str, headline: str, lede: str) -> dict:
    cache = await asyncio.to_thread(_load_cache)
    prompts = _load_prompts()
    entry = cache.get(url, {})
    if entry.get("revision") == _revision(url, headline, lede, prompts):
        cached = _cached_summary(entry)
        if cached:
            if not cached.get("context") or entry.get("context_revision") != _context_revision(prompts):
                cached.pop("context", None)
            return cached

    logger.info("On-demand summarize: %r", headline[:60])

    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
    }
    async with _summary_slots, httpx.AsyncClient(timeout=ARTICLE_FETCH_TIMEOUT, headers=HEADERS) as client:
        story = {"url": url, "headline": headline, "lede": lede}
        enriched = await _summarize_one(client, story, cache, include_context=False)

    if url and enriched.get("summary_detail"):
        await asyncio.to_thread(_merge_cache, {url: cache[url]})

    # Remap internal keys to the on-demand API shape
    if not enriched.get("summary_brief") or not enriched.get("summary_detail"):
        return {"accessible": enriched.get("accessible"), "error": enriched.get("error", "model_failed")}

    result = {
        "brief": enriched["summary_brief"],
        "detail": enriched.get("summary_detail", ""),
        "accessible": enriched.get("accessible"),
        "ai_source": enriched.get("ai_source"),
    }
    if enriched.get("summary_context"):
        result["context"] = enriched["summary_context"]
    return result
