"""Shared LLM call utility — wraps litellm.acompletion boilerplate."""
import asyncio
import logging
from typing import Any

logger = logging.getLogger("llm")


async def call_llm(
    system: str,
    user: str,
    *,
    model: str | None = None,
    max_tokens: int = 512,
    retry_truncated: bool = True,
    api_key: str | None = None,
    api_base: str | None = None,
) -> str:
    """
    Call litellm.acompletion with system+user messages.
    Returns the stripped response text.
    Re-raises on failure so callers can log at the appropriate level with context.

    Parameters default to config values when None:
      model    → AI_MODEL
      api_key  → AI_API_KEY (empty string treated as absent)
      api_base → AI_API_BASE (empty string treated as absent)
    """
    import litellm
    from src.config import AI_MODEL, AI_API_KEY, AI_API_BASE

    effective_model = model or AI_MODEL
    effective_key = api_key if api_key is not None else (AI_API_KEY or None)
    effective_base = api_base if api_base is not None else (AI_API_BASE or None)

    kwargs: dict[str, Any] = {
        "model": effective_model,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if effective_key:
        kwargs["api_key"] = effective_key
    if effective_base:
        kwargs["api_base"] = effective_base

    # Keep both attempts within one deadline. A truncated response can contain
    # only reasoning tokens, or a plausible but incomplete list of story IDs.
    async with asyncio.timeout(120):
        choice = (await litellm.acompletion(**kwargs)).choices[0]
        if retry_truncated and choice.finish_reason in ("length", "max_tokens"):
            kwargs["max_tokens"] = max_tokens * 2
            logger.warning("LLM output truncated at %d tokens; retrying once with %d",
                           max_tokens, kwargs["max_tokens"])
            choice = (await litellm.acompletion(**kwargs)).choices[0]

    if choice.finish_reason in ("length", "max_tokens"):
        raise ValueError(
            f"LLM response truncated at max_tokens={kwargs['max_tokens']} (finish_reason={choice.finish_reason})"
        )
    return choice.message.content.strip()
