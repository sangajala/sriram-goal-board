"""Thin wrapper around the Anthropic Messages API for JSON-shaped answers.

Every agent asks Claude for one structured object. The wrapper owns the
model id, the structured-output config, refusal handling, and error
translation, so each agent only supplies a prompt and a JSON schema.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from ..config import ANTHROPIC_API_KEY, MODEL

logger = logging.getLogger(__name__)

# Opt into server-side refusal fallbacks: if a safety classifier declines the
# request, the API routes it to a comparable model instead of failing.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

_client: Optional[Any] = None


class AgentUnavailable(RuntimeError):
    """Raised when Claude could not answer; callers fall back to heuristics."""


def ai_enabled() -> bool:
    return bool(ANTHROPIC_API_KEY)


def _get_client() -> Any:
    global _client
    if _client is None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise AgentUnavailable("the anthropic package is not installed") from exc
        _client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    return _client


def ask_json(
    *,
    system: str,
    prompt: str,
    schema: Dict[str, Any],
    effort: str = "medium",
    max_tokens: int = 8000,
) -> Dict[str, Any]:
    """Send one request and return the parsed JSON object Claude replied with."""
    if not ai_enabled():
        raise AgentUnavailable("ANTHROPIC_API_KEY is not set")

    client = _get_client()
    try:
        import anthropic

        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": schema},
            },
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )
    except anthropic.APIStatusError as exc:
        logger.warning("Claude returned %s: %s", exc.status_code, exc)
        raise AgentUnavailable(f"Claude returned HTTP {exc.status_code}") from exc
    except anthropic.APIConnectionError as exc:
        logger.warning("Could not reach Claude: %s", exc)
        raise AgentUnavailable("could not reach the Claude API") from exc

    if response.stop_reason == "refusal":
        raise AgentUnavailable("Claude declined to answer this request")

    text = next((block.text for block in response.content if block.type == "text"), "")
    if not text.strip():
        raise AgentUnavailable("Claude returned an empty response")
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AgentUnavailable("Claude returned malformed JSON") from exc
    if not isinstance(parsed, dict):
        raise AgentUnavailable("Claude returned JSON that was not an object")
    return parsed
