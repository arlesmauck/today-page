"""AI-powered news curation — selects the most newsworthy stories from the pool."""
import hashlib
import json
import logging
import re
from datetime import datetime, timezone

from src.config import REFRESH_INTERVAL, DATA_DIR, AI_MODEL
from src.app_settings import (
    get_news_curation_enabled, get_quality_gate, get_stories_per_category,
)
from src.news import NEWS_FILE, load_news

logger = logging.getLogger("news_curator")

CURATION_CACHE_FILE = DATA_DIR / "curation_cache.json"
UNSELECTED_STORIES_FILE = DATA_DIR / "unselected_stories.json"

DEFAULT_CURATION_PROMPT = """\
You are the editor of a personal morning briefing. Your reader has limited attention and \
trusts you to spend it well. Your job is to bring genuinely important news to their \
attention and to leave everything else out.

THE TEST FOR IMPORTANCE
Ask of every story: did something actually change, and would a well-informed reader still \
think it was worth knowing a month from now?
  - Consequence: it changes policy, law, prices, safety, borders, treatments, or livelihoods.
  - Scale: many people are affected, or a few are affected profoundly.
  - Evidence: named sources, official actions, published findings, verifiable numbers.
  - Substance over noise: something happened or was decided, not merely said, teased, or predicted.

ALWAYS REJECT, in every category and every mode:
  - Curiosity-gap headlines that withhold the point ("what happened next", "the real reason").
  - Outrage and engagement bait: manufactured conflict, "slams", "destroys", "erupts over".
  - Reaction coverage: someone responding to a post, quote, or clip; social-media pile-ons.
  - Viral moments, memes, and oddities with no broader consequence.
  - Celebrity, royal, and influencer gossip; entertainment fluff.
  - Listicles, rankings, quizzes, and "everything you need to know" aggregation with no original reporting.
  - Sponsored content, deals and affiliate posts, and product marketing dressed as news.
  - Pure speculation: rumors, uncorroborated leaks, anonymous-source-only claims, market predictions.
  - Opinion and columns presented as reporting.
  - Routine ticker movement, minor crime blotter, ordinary weather, and match results.
  - Follow-ups that add no new facts to a story already told.
These rejections describe the story, not the beat. If a category is explicitly about markets, \
sports, or entertainment, judge within that beat by the same standard of substance.

Each category below is tagged with a display mode in brackets — follow it exactly.

STRICT [STRICT]: apply an absolute standard, not a relative one.
  - Select only stories that clearly pass the test for importance above.
  - Do not fill a quota. If nothing clears the bar, return an empty list for that category. \
0 is a correct and expected answer.
  - When several stories cover one event, keep only the one with the most substance.

RELAXED [RELAXED]: select 2-4 of the best stories available.
  - Relaxed lowers the bar for significance, never the bar for quality — every rejection \
rule above still applies.
  - Genuinely interesting or informative is enough: useful explanation, research, or craft.
  - Pick at least 1 if any story qualifies. Fewer is fine when the pool is weak.

Judge the story, not the headline. A dull headline over real reporting beats an exciting \
headline over nothing. If a story's only claim to attention is how it is worded, drop it.

Respond with valid JSON only, no markdown fences:
{
  "World": [
    {"id": 1, "reason": "brief reason why selected (max 10 words)"},
    {"id": 3, "reason": "..."}
  ],
  "Technology": [...]
}

The reason says what makes the story consequential — not a restatement of the headline.
Include only categories that have stories worth selecting."""


def _get_curation_prompt() -> str:
    """Return active curation prompt, falling back to hardcoded default."""
    try:
        from src.ai_summarizer import _load_prompts
        return _load_prompts().get("curation_prompt") or DEFAULT_CURATION_PROMPT
    except Exception:
        return DEFAULT_CURATION_PROMPT


def _input_hash(stories: list[dict]) -> str:
    """Invalidate selection when story content, instructions or gates change."""
    fields = ("url", "category", "source", "headline", "lede")
    inputs = sorted(tuple(s.get(key) or "" for key in fields) for s in stories)
    gates = sorted(
        f"{cat}:{get_quality_gate(cat)}"
        for cat in {s.get("category", "") for s in stories}
    )
    return hashlib.sha256(json.dumps([inputs, gates, AI_MODEL, _get_curation_prompt()]).encode()).hexdigest()[:16]


def _load_cache() -> dict:
    if not CURATION_CACHE_FILE.exists():
        return {}
    try:
        return json.loads(CURATION_CACHE_FILE.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


def _save_cache(cache: dict) -> None:
    CURATION_CACHE_FILE.write_text(json.dumps(cache, indent=2, ensure_ascii=False))


def _build_prompt_message(stories_by_category: dict[str, list[tuple[int, dict]]]) -> str:
    """Build the user message listing all stories with IDs and per-category mode tag."""
    lines = []
    for category, numbered_stories in stories_by_category.items():
        mode = get_quality_gate(category).upper()
        lines.append(f"=== {category.upper()} [{mode}] ===")
        for story_id, story in numbered_stories:
            headline = story.get("headline", "")
            lede = story.get("lede", "")
            source = story.get("source", "")
            lines.append(f"ID:{story_id}  [{source}] {headline}")
            if lede:
                lines.append(f"      {lede}")
        lines.append("")
    return "\n".join(lines).strip()


def _parse_llm_response(text: str, id_to_story: dict[int, dict]) -> dict[str, str]:
    """
    Parse LLM JSON response into {url: reason} dict.
    Returns empty dict on any parse failure.
    """
    # Strip markdown fences if model wrapped in ```json ... ```
    text = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.MULTILINE)
    text = re.sub(r"```\s*$", "", text.strip(), flags=re.MULTILINE)

    try:
        data = json.loads(text.strip())
    except json.JSONDecodeError as e:
        logger.warning("LLM response JSON parse failed: %s — raw: %.200s", e, text)
        return {}

    if not isinstance(data, dict):
        logger.warning("LLM response was not a JSON object — raw: %.200s", text)
        return {}

    selections: dict[str, str] = {}
    for category, items in data.items():
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            story_id = item.get("id")
            if isinstance(story_id, str) and story_id.strip().isdigit():
                story_id = int(story_id.strip())  # models sometimes emit string IDs
            reason = str(item.get("reason", "")).strip()
            if story_id is not None and story_id in id_to_story:
                url = id_to_story[story_id].get("url", "")
                if url:
                    selections[url] = reason
    return selections


async def _call_curation_llm(user_message: str) -> str | None:
    """Call AI_MODEL with the curation prompt. Returns raw text or None on failure."""
    from src.llm import call_llm
    try:
        return await call_llm(
            _get_curation_prompt(),
            user_message,
            # Allow enough room for the JSON selection response and model reasoning.
            max_tokens=8192,
        )
    except Exception as e:
        logger.error("Curation LLM call failed: %s", e)
        return None


async def curate_news() -> int:
    """
    Read news.json, have AI select the most newsworthy stories per category,
    write selected stories back to news.json (with selected_reason field),
    write unselected stories to unselected_stories.json.
    Returns count of unselected stories.
    No-op (returns 0) if curation is disabled in settings.
    """
    if not get_news_curation_enabled():
        return 0

    stories = load_news()
    if not stories:
        UNSELECTED_STORIES_FILE.write_text("[]")
        return 0

    current_hash = _input_hash(stories)
    cache = _load_cache()

    # Scheduled runs sleep a full interval after completion. Allow reuse across cycles.
    if cache.get("input_hash") == current_hash:
        try:
            cached_at = datetime.fromisoformat(cache["curated_at"])
            age_seconds = (datetime.now(timezone.utc) - cached_at).total_seconds()
            if 0 <= age_seconds < min(4 * REFRESH_INTERVAL, 6 * 3600):
                selections: dict[str, str] = cache.get("selections", {})
                logger.info("Curation cache hit — reusing selection for unchanged story pool")
                return _apply_selections(stories, selections)
        except (KeyError, ValueError):
            pass

    # Build category → [(id, story)] mapping with sequential IDs
    stories_by_category: dict[str, list[tuple[int, dict]]] = {}
    id_to_story: dict[int, dict] = {}
    story_id = 1
    for story in stories:
        cat = story.get("category", "Uncategorized")
        stories_by_category.setdefault(cat, []).append((story_id, story))
        id_to_story[story_id] = story
        story_id += 1

    user_message = _build_prompt_message(stories_by_category)
    logger.info(
        "Curating %d stories across %d categories (model: %s)",
        len(stories), len(stories_by_category), AI_MODEL,
    )

    raw = await _call_curation_llm(user_message)
    if raw is None:
        logger.error("Curation failed — showing all %d stories", len(stories))
        UNSELECTED_STORIES_FILE.write_text("[]")
        return 0

    selections = _parse_llm_response(raw, id_to_story)
    if not selections:
        logger.error("Curation response could not be parsed — showing all %d stories", len(stories))
        UNSELECTED_STORIES_FILE.write_text("[]")
        return 0

    # Save to cache
    cache = {
        "input_hash": current_hash,
        "selections": selections,
        "curated_at": datetime.now(timezone.utc).isoformat(),
    }
    _save_cache(cache)

    return _apply_selections(stories, selections)


def _apply_selections(stories: list[dict], selections: dict[str, str]) -> int:
    """
    Partition stories into selected/unselected using the selections dict {url: reason}.
    Writes news.json and unselected_stories.json. Returns unselected count.
    """
    selected: list[dict] = []
    unselected: list[dict] = []

    for story in stories:
        url = story.get("url", "")
        if url in selections:
            selected.append({**story, "selected_reason": selections[url]})
        else:
            unselected.append(story)

    # Re-enforce per-category cap on selected stories (preserving AI's order)
    per_category = get_stories_per_category()
    by_category: dict[str, list[dict]] = {}
    for s in selected:
        by_category.setdefault(s.get("category", ""), []).append(s)

    final_selected: list[dict] = []
    for cat_stories in by_category.values():
        final_selected.extend(cat_stories[:per_category])

    logger.info(
        "Curation: %d selected from %d stories across %d categories, %d set aside",
        len(final_selected), len(stories), len(by_category), len(unselected),
    )

    NEWS_FILE.write_text(json.dumps(final_selected, indent=2, ensure_ascii=False))
    UNSELECTED_STORIES_FILE.write_text(json.dumps(unselected, indent=2, ensure_ascii=False))

    return len(unselected)
