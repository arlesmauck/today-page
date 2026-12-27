"""Generate a prose morning briefing paragraph from the day's top stories."""
import hashlib
import json
import logging
import re
from itertools import zip_longest
from datetime import datetime, timezone

from src.app_settings import get_timezone
from src.config import AI_MODEL, AI_SUMMARY_ENABLED, DATA_DIR, _MAX_BRIEFING_CANDIDATES as _MAX_CANDIDATES
from src.news import load_news

logger = logging.getLogger("morning_briefer")

BRIEFING_FILE = DATA_DIR / "morning_briefing.json"

# Bumped when the briefing format changes so stale entries regenerate
CACHE_VERSION = 5
# Some providers count internal reasoning against the output limit.
BRIEFING_TOKEN_LIMIT = 4096

# Step 1: select the most significant stories from the full pool
DEFAULT_SELECTION_PROMPT = """\
You are an editor deciding what deserves the reader's attention first in a morning briefing.
From the numbered list below, select the 3-5 most consequential stories of the day.
Judge by real-world impact: what actually changed, who it affects, and whether it will still \
matter next month. Prefer verified specifics over vague or speculative claims.
Reject clickbait, outrage and reaction pieces, celebrity and viral items, listicles, opinion, \
and marketing — however prominently they are placed. Never pick a story for its headline alone.
When several stories cover the same event, pick only the strongest one.
Rank by newsworthiness alone, most consequential first. Ignore list position and category balance.
All five stories can come from the same category, including World. Never substitute a less
important story for variety.
Fewer than 3 is the right answer when the day is genuinely thin.
Respond with a JSON array of the story numbers you selected. Example: [1, 4, 7]
Nothing else — just the JSON array."""

# Step 2: write the briefing from the selected stories only
DEFAULT_BRIEFING_PROMPT = """\
You are writing the opening of a personal morning news briefing for a reader who wants to \
know what actually happened, in as few words as possible.
For each story below, write one clear factual sentence: what happened, who is involved, and \
the consequence that makes it worth knowing.
Lead with the substance. Use the concrete names, numbers, and dates from the story rather \
than adjectives.
Do not use urgency or drama ("shocking", "explosive", "breaking", "amid growing fears").
Do not use filler or transitions ("In today's news…", "Meanwhile…"). Do not start with \
"Today". Do not use bullet points, headers, or markdown.
Attribute anything contested or claimed by one interested party ("the ministry said…"), and \
say plainly when something is alleged or projected rather than established.
Say only what the stories support — no speculation about what happens next.
Do not invent connections between unrelated stories. If two stories are genuinely connected, \
you may note that in a sentence. Otherwise treat each on its own terms.
Use one line per story. Start each line with its supplied number in brackets, e.g. [1],
followed by that story's sentence. Keep the supplied order. Output nothing else."""


def _get_selection_prompt() -> str:
    try:
        from src.ai_summarizer import _load_prompts
        return _load_prompts().get("selection_prompt") or DEFAULT_SELECTION_PROMPT
    except Exception:
        return DEFAULT_SELECTION_PROMPT


def _get_briefing_prompt() -> str:
    try:
        from src.ai_summarizer import _load_prompts
        return _load_prompts().get("briefing_prompt") or DEFAULT_BRIEFING_PROMPT
    except Exception:
        return DEFAULT_BRIEFING_PROMPT


def _candidates(stories: list[dict]) -> list[dict]:
    """Give each category a turn before taking another story from the same feed."""
    groups = {}
    for story in stories:
        if story.get("headline"):
            groups.setdefault(story.get("category", ""), []).append(story)
    pool = []
    seen = set()
    for row in zip_longest(*groups.values()):
        for story in row:
            if len(pool) >= _MAX_CANDIDATES:
                return pool
            if story:
                key = story.get("url") or story["headline"]
                if key not in seen:
                    seen.add(key)
                    pool.append(story)
    return pool


def _input_hash(stories: list[dict]) -> str:
    fields = ("url", "category", "source", "headline", "lede")
    inputs = [[s.get(k) for k in fields] for s in stories]
    key = [datetime.now(get_timezone()).date().isoformat(), AI_MODEL,
           _get_selection_prompt(), _get_briefing_prompt(), inputs]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


def current_briefing(stories: list[dict]) -> dict:
    """Only publish prose that matches today's visible inputs and configuration."""
    cache = _load_cache()
    if (isinstance(cache, dict) and cache.get("version") == CACHE_VERSION
            and isinstance(cache.get("briefing"), str) and cache["briefing"].strip()
            and stories and cache.get("input_hash") == _input_hash(_candidates(stories))):
        return cache
    return {}


def _load_cache() -> dict:
    if not BRIEFING_FILE.exists():
        return {}
    try:
        return json.loads(BRIEFING_FILE.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


def _build_candidate_message(stories: list[dict]) -> str:
    """Number all stories for the selection step."""
    lines = []
    for i, s in enumerate(stories, 1):
        headline = s.get("headline", "")
        lede = s.get("lede", "")
        source = s.get("source", "")
        cat = s.get("category", "")
        line = f"{i}. [{cat} / {source}] {headline}"
        if lede:
            line += f"\n   {lede[:150]}"
        lines.append(line)
    return "\n\n".join(lines)


async def _llm_call(system: str, user: str, max_tokens: int) -> str | None:
    """Single LLM call. Returns raw text or None on failure."""
    from src.llm import call_llm
    try:
        return await call_llm(system, user, max_tokens=max_tokens)
    except Exception as e:
        logger.error("LLM call failed: %s", e)
        return None


def _parse_selection(raw: str, candidates: list[dict]) -> list[dict] | None:
    """Distinguish an intentional empty list from an unusable answer."""
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw, flags=re.I)
    try:
        indices = json.loads(text)
    except ValueError:
        return None
    if isinstance(indices, dict):
        indices = indices.get("selected", indices.get("indices"))
    if not isinstance(indices, list):
        return None
    if not indices:
        return []
    selected = []
    for idx in indices:
        if isinstance(idx, str) and idx.strip().isascii() and idx.strip().isdigit() and len(idx) <= 5:
            idx = int(idx)
        if type(idx) is int and 1 <= idx <= len(candidates) and candidates[idx - 1] not in selected:
            selected.append(candidates[idx - 1])
            if len(selected) == 5:
                break
    return selected or None


async def _select_stories(candidates: list[dict]) -> list[dict] | None:
    """Retry invalid output once, without replacing editorial ranking with feed order."""
    user_message = _build_candidate_message(candidates)
    prompt = _get_selection_prompt()
    for attempt in range(2):
        raw = await _llm_call(prompt, user_message, max_tokens=BRIEFING_TOKEN_LIMIT)
        if raw is None:
            logger.warning("Story selection request failed")
            return None
        selected = _parse_selection(raw, candidates)
        if selected is not None:
            logger.info("Story selection: chose %d from %d candidates", len(selected), len(candidates))
            return selected
        logger.warning("Story selection returned invalid IDs or format (attempt %d)", attempt + 1)
        prompt += "\nReturn only a JSON array of up to five integer story IDs, with no explanation."
    return None


async def generate_briefing() -> str | None:
    """
    Two-step process:
      1. LLM selects the most significant stories from the full pool.
      2. LLM writes a briefing sentence per selected story.
    Cache-first: same story pool → same result, no LLM calls.
    Returns briefing text, or None on error / no stories.
    No-op if AI_SUMMARY_ENABLED is False.
    """
    if not AI_SUMMARY_ENABLED:
        return None

    all_stories = load_news()
    if not all_stories:
        return None

    candidates = _candidates(all_stories)
    if not candidates:
        return None
    cache = current_briefing(all_stories)
    if cache:
        return cache["briefing"]
    current_hash = _input_hash(candidates)

    # Step 1: select top stories
    selected = await _select_stories(candidates)
    if selected is None:
        logger.warning("Morning briefing unavailable: ranking failed")
        return None
    if not selected:
        logger.info("Morning briefing skipped: no stories selected")
        return None

    # Step 2: write briefing from selected stories only
    lines = []
    for number, s in enumerate(selected, 1):
        cat = s.get("category", "")
        headline = s.get("headline", "")
        lede = s.get("lede", "")
        line = f"[{number}] {cat}: {headline}"
        if lede:
            line += f"\n  {lede}"
        lines.append(line)
    user_message = "\n\n".join(lines)

    briefing = await _llm_call(_get_briefing_prompt(), user_message, max_tokens=BRIEFING_TOKEN_LIMIT)
    if not briefing or not briefing.strip():
        logger.warning("Morning briefing unavailable: writing failed for %d ranked stories", len(selected))
        return None

    # Only link explicitly identified sentences. Punctuation is ambiguous in prose.
    sentences = []
    parts = [line.strip() for line in briefing.splitlines() if line.strip()]
    if len(parts) == len(selected):
        for number, part in enumerate(parts, 1):
            prefix = f"[{number}]"
            sentence = part.removeprefix(prefix).strip()
            if not part.startswith(prefix) or not sentence:
                sentences = []
                break
            sentences.append(sentence)
    if sentences:
        briefing = " ".join(sentences)

    BRIEFING_FILE.write_text(json.dumps({
        "sentences": sentences,
        "version": CACHE_VERSION,
        "input_hash": current_hash,
        "briefing": briefing,
        "selected_urls": [s.get("url") for s in selected if s.get("url")],
        "selected_headlines": [s.get("headline", "") for s in selected],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }, indent=2, ensure_ascii=False))

    logger.info("Morning briefing generated (%d chars) from %d selected stories",
                len(briefing), len(selected))
    return briefing
