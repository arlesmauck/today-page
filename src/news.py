"""Fetch and cache news stories from RSS feeds."""
import json
from html import unescape
from itertools import zip_longest
import logging
import os
import re
from datetime import datetime, timezone

import asyncio

import feedparser
import httpx
from urllib.parse import quote

from src.config import DATA_DIR, MAX_ARTICLE_CHARS
from src.app_settings import (
    get_feeds, get_location_name, get_stories_per_category, load_settings,
)

logger = logging.getLogger("news")


NEWS_FILE = DATA_DIR / "news.json"
# Retain only this refresh's publisher text, outside the public news payload.
_feed_text: dict[tuple[str, str], str] = {}


def feed_article(url: str, headline: str) -> str:
    return _feed_text.get((url, headline), "")


# Google News topic feeds — aggregate from hundreds of publishers.
# These are the primary broad-coverage sources, no config required.
# Default feeds — direct publisher RSS that return real article URLs
# (needed for AI article fetching to work)
DEFAULT_FEEDS = [
    ("World",      "NEWS_FEED_WORLD_URL",  "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("Technology", "NEWS_FEED_TECH_URL",   "https://feeds.arstechnica.com/arstechnica/technology-lab"),
    ("Science",    "NEWS_FEED_SCI_URL",    "https://www.sciencedaily.com/rss/top/science.xml"),
    ("Health",     "NEWS_FEED_HEALTH_URL", "https://feeds.bbci.co.uk/news/health/rss.xml"),
    ("US",         "NEWS_FEED_US_URL",     "https://feeds.npr.org/1001/rss.xml"),
]

# Google News topic feeds — broader coverage alongside direct publisher RSS.
# Same category labels so stories merge into existing tabs.
# Disable individually: NEWS_GNEWS_WORLD=false, etc.
_GNEWS_BASE = "https://news.google.com/rss/topics"
SUPPLEMENTARY_FEEDS = [
    ("World",      "NEWS_GNEWS_WORLD",  f"{_GNEWS_BASE}/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGx1YlY4U0FtVnVHZ0pWVXlnQVAB"),
    # Technology/Science use the classic topic-URL style — the opaque topic IDs
    # expire (404) but this style 302s to the current one. World/Health IDs
    # verified working 2026-09; switch them to this style if they ever 404.
    ("Technology", "NEWS_GNEWS_TECH",   "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-US&gl=US&ceid=US:en"),
    ("Science",    "NEWS_GNEWS_SCI",    "https://news.google.com/rss/headlines/section/topic/SCIENCE?hl=en-US&gl=US&ceid=US:en"),
    ("Health",     "NEWS_GNEWS_HEALTH", f"{_GNEWS_BASE}/CAAqIQgKIhtDQkFTRGdvSUwyMHZNR3QwTlRFU0FtVnVLQUFQAQ"),
]

# Maps env var category keys → category labels used in the app.
# Used to detect NEWS_FEED_{KEY}_{SUFFIX}_URL vars that should merge into
# an existing category tab rather than create a new one.
_CATEGORY_KEY_MAP = {
    "WORLD":  "World",
    "TECH":   "Technology",
    "SCI":    "Science",
    "HEALTH": "Health",
    "US":     "US",
    "LOCAL":  "Local",
}


def _strip_html(text: str) -> str:
    """Remove HTML tags and collapse whitespace."""
    text = re.sub(r"<[^>]+>", "", text or "")
    return re.sub(r"\s+", " ", text).strip()


def _auto_local_url(location: str) -> str:
    """Google News search feed for a location name — used for the Local tab."""
    encoded = quote(location)
    return f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"


def _direct_feeds() -> list[tuple[str, str]]:
    """
    Direct publisher feeds as [(category, url), ...].

    settings.json feeds take precedence when configured. Otherwise fall back
    to the legacy env-var behaviour: app defaults, overridable per category,
    plus NEWS_FEED_* scans (NEWS_FEED_{KEY}_{SUFFIX}_URL merges into an
    existing category tab, NEWS_FEED_{ANYTHING}_URL creates a new tab).

    Excludes the supplementary Google News feeds and the auto-generated
    Local feed — those are added in _load_feeds and always derived from
    current config, so they never get baked into saved settings.
    """
    settings_feeds = get_feeds()
    if settings_feeds is not None:
        feeds: dict[str, str] = {}
        additional: list[tuple[str, str]] = []
        for f in settings_feeds:
            if f["category"] in feeds:
                additional.append((f["category"], f["url"]))
            else:
                feeds[f["category"]] = f["url"]
        result = list(feeds.items())
        result.extend(additional)
        return result

    # Legacy env-var behaviour
    known_env_vars = {env_var for _, env_var, _ in DEFAULT_FEEDS}
    feeds = {
        label: os.environ.get(env_var, default_url)
        for label, env_var, default_url in DEFAULT_FEEDS
    }
    additional: list[tuple[str, str]] = []
    for key, val in sorted(os.environ.items()):
        if not (key.startswith("NEWS_FEED_") and key.endswith("_URL") and val):
            continue
        if key in known_env_vars:
            continue
        body = key.removeprefix("NEWS_FEED_").removesuffix("_URL")  # e.g. WORLD_REUTERS
        parts = body.split("_", 1)
        if len(parts) == 2 and parts[0] in _CATEGORY_KEY_MAP:
            # Merges into existing category
            additional.append((_CATEGORY_KEY_MAP[parts[0]], val))
        else:
            # New tab
            label = body.replace("_", " ").title()
            feeds[label] = val

    result = list(feeds.items())
    result.extend(additional)
    return result


def editable_feeds() -> list[dict]:
    """Feeds shown in the settings UI: direct feeds only, as dicts."""
    return [
        {"category": category, "label": "", "url": url}
        for category, url in _direct_feeds()
    ]


def _derived_categories() -> list[str]:
    """Categories implied by the feed config when settings.json has no explicit list.
    Feeds commonly share a category (multiple sources per tab), so dedupe."""
    cats: list[str] = []
    for cat, _ in _direct_feeds():
        if cat not in cats:
            cats.append(cat)
    if get_location_name() and "Local" not in cats:
        cats.append("Local")
    for label, _, _ in SUPPLEMENTARY_FEEDS:
        if label not in cats:
            cats.append(label)
    return cats


def effective_categories() -> list[str]:
    """
    Categories the app recognizes, in tab order.

    An explicit `categories` list in settings.json is authoritative — feed
    categories are unioned in so a feed can still introduce a new tab.
    Without one, categories are derived from the feed config, including the
    auto Local tab and the supplementary Google News categories. The
    auto-Local and supplementary feeds only load for categories present here,
    which is what makes a deleted category stay deleted.
    """
    saved = load_settings().get("categories")
    cats: list[str] = []
    if isinstance(saved, list):
        for c in saved:
            if isinstance(c, str) and c.strip() and c.strip() not in cats:
                cats.append(c.strip())
    if not cats:
        return _derived_categories()
    for cat, _ in _direct_feeds():
        if cat not in cats:
            cats.append(cat)
    return cats


def _load_feeds() -> list[tuple[str, str]]:
    """
    Return [(category, url), ...] for all feeds to fetch:
    direct feeds (settings or env), the auto-generated Local feed, and the
    supplementary Google News topic feeds. The auto Local and supplementary
    feeds only load for categories in effective_categories().
    """
    feeds = _direct_feeds().copy()
    categories = set(effective_categories())

    # Auto-add Local tab from Google News search if configured and not already covered
    location = get_location_name()
    if location and "Local" in categories and not any(cat == "Local" for cat, _ in feeds):
        # Direct publisher URLs and RSS article bodies work with More detail.
        if re.fullmatch(r"denver(?:,?\s+(?:co|colorado))?", location.strip(), re.I):
            feeds.extend([
                ("Local", "https://denverite.com/feed/"),
                ("Local", "https://coloradosun.com/feed/"),
            ])
        feeds.append(("Local", _auto_local_url(location)))
        logger.debug("Auto-added Local feed for %r via Google News search", location)

    for label, env_var, url in SUPPLEMENTARY_FEEDS:
        if label not in categories:
            continue
        if os.environ.get(env_var, "true").lower() not in ("false", "0", "no", "off"):
            feeds.append((label, url))
    return feeds


async def _fetch_feed(client: httpx.AsyncClient, category: str, url: str) -> list[dict]:
    """Fetch one RSS feed and return parsed stories."""
    try:
        resp = await client.get(url, follow_redirects=True)
        resp.raise_for_status()
        parsed = await asyncio.to_thread(feedparser.parse, resp.text)
    except Exception as e:
        logger.warning("Feed fetch failed (%s): %s", url, e)
        return []

    per_category = get_stories_per_category() * 2
    feed_title = parsed.feed.get("title", url.split("/")[2])
    stories = []
    for entry in parsed.entries[:per_category]:
        # Google News embeds the publisher in entry.source; fall back to feed title
        source_name = (
            entry.get("source", {}).get("title")
            or feed_title
        )

        headline = _strip_html(entry.get("title", ""))
        # Google News appends " - Publisher Name" to titles — strip it
        if source_name and headline.endswith(f" - {source_name}"):
            headline = headline[: -len(f" - {source_name}")].strip()

        lede = _strip_html(entry.get("summary", entry.get("description", "")))
        if url.startswith("https://news.google.com/"):
            # Google often returns just the headline and publisher as the description.
            normalized = " ".join(unescape(lede).split())
            if normalized in (headline, f"{headline} {source_name}", f"{headline} - {source_name}"):
                lede = ""
        if len(lede) > 200:
            lede = lede[:197].rsplit(" ", 1)[0] + "…"

        # Some publishers include the complete article in content:encoded.
        body = max((unescape(_strip_html(part.get("value", "")))
                    for part in entry.get("content", [])), key=len, default="")
        stories.append({
            **({"_body": body[:MAX_ARTICLE_CHARS]} if len(body) >= 600 else {}),
            "source": source_name,
            "headline": headline,
            "lede": lede,
            "url": entry.get("link", ""),
            "published_at": entry.get("published", ""),
            "category": category,
        })
    return stories


async def refresh_news() -> list[dict]:
    """Fetch primary feeds, fill gaps from supplements and save unique stories."""
    feeds = _load_feeds()
    per_category = get_stories_per_category() * 2
    categories: dict[str, list[str]] = {}
    for category, url in feeds:
        categories.setdefault(category, []).append(url)
    supplements = {url for _, _, url in SUPPLEMENTARY_FEEDS}

    if get_location_name():
        supplements.add(_auto_local_url(get_location_name()))

    async def fetch_category(client, category, urls):
        # Preserve feed priority. Each category can fall back independently.
        primary = [url for url in urls if url not in supplements]
        fallback = [url for url in urls if url in supplements]
        kept = {}
        for group in (primary, fallback):
            if not group:
                continue
            results = await asyncio.gather(
                *(_fetch_feed(client, category, url) for url in group),
                return_exceptions=True,
            )
            batches = []
            for result in results:
                if isinstance(result, Exception):
                    logger.warning("Feed failed for %s: %s", category, result)
                    continue
                batches.append(result)
            # Give every configured publisher a chance before applying the cap.
            for row in zip_longest(*batches):
                for story in row:
                    if story and story["url"]:
                        kept.setdefault(story["url"], story)
                    if len(kept) >= per_category:
                        return list(kept.values())
        return list(kept.values())

    async with httpx.AsyncClient(timeout=20.0) as client:
        groups = await asyncio.gather(
            *(fetch_category(client, cat, urls) for cat, urls in categories.items())
        )
    all_stories = [story for group in groups for story in group]
    _feed_text.clear()
    for story in all_stories:
        body = story.pop("_body", "")
        if body:
            _feed_text[(story["url"], story["headline"])] = body
    category_counts = {}
    for s in all_stories:
        category_counts[s["category"]] = category_counts.get(s["category"], 0) + 1
    logger.info(
        "News fetched — %d stories: %s",
        len(all_stories),
        ", ".join(f"{cat} ({n})" for cat, n in category_counts.items()),
    )
    NEWS_FILE.write_text(json.dumps(all_stories, indent=2, ensure_ascii=False))
    return all_stories


def load_news() -> list[dict]:
    """Load cached news from disk."""
    if not NEWS_FILE.exists():
        return []
    try:
        return json.loads(NEWS_FILE.read_text())
    except (json.JSONDecodeError, OSError):
        return []


def news_categories() -> list[str]:
    """
    Ordered unique category labels from the current story cache, ordered by
    the configured categories; any leftover cache categories follow.
    """
    story_cats = list(dict.fromkeys(
        s.get("category", "") for s in load_news() if s.get("category", "")
    ))
    ordered = [c for c in effective_categories() if c in set(story_cats)]
    ordered.extend(c for c in story_cats if c not in ordered)
    return ordered
