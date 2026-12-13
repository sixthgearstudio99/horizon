"""Thin wrapper round the Claude Messages API for structured JSON calls."""

from __future__ import annotations

import json
import logging
from typing import Any

import anthropic

log = logging.getLogger(__name__)

# Server-side refusal fallback: if the primary model declines, the API re-runs
# the same request on a fallback model inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(RuntimeError):
    pass


class Claude:
    def __init__(self, model: str, client: anthropic.Anthropic | None = None):
        self.model = model
        # Resolves ANTHROPIC_API_KEY, or an `ant auth login` profile.
        self.client = client or anthropic.Anthropic(max_retries=4)

    def json_call(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        effort: str = "medium",
        max_tokens: int = 32000,
    ) -> dict[str, Any]:
        """Send one request constrained to `schema` and return the parsed JSON."""
        with self.client.beta.messages.stream(
            model=self.model,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": prompt}],
            thinking={"type": "adaptive"},
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        ) as stream:
            message = stream.get_final_message()

        log.debug("Claude usage: %s (request %s)", message.usage, getattr(message, "id", ""))
        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            raise LLMError(f"Claude declined the request: {getattr(details, 'explanation', '')}")
        if message.stop_reason == "max_tokens":
            raise LLMError("Claude hit max_tokens before finishing; lower the batch size.")
        text = "".join(b.text for b in message.content if b.type == "text")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError(f"Claude returned invalid JSON: {exc}: {text[:300]}") from exc
