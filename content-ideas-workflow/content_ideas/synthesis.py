"""Step D (part 1): turn scored research into insights + 5 content concepts."""

from __future__ import annotations

import json
import logging
from typing import Any

from .config import Settings
from .llm import Claude
from .models import ContentItem, WeeklySynthesis
from .prompts import synthesis_prompt, synthesis_system

log = logging.getLogger(__name__)

_STR = {"type": "string"}
_STR_LIST = {"type": "array", "items": _STR}

DEFAULT_CONCEPT_FORMATS = ["Reel / TikTok video", "Instagram carousel", "TikTok photo slideshow",
                           "Newsletter feature"]


def concept_formats(settings: Settings) -> list[str]:
    return list(settings.section("report").get("concept_formats") or DEFAULT_CONCEPT_FORMATS)


def synthesis_schema(settings: Settings) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "week_headline": _STR,
            "executive_summary": _STR,
            "youtube_insights": _STR_LIST,
            "social_insights": _STR_LIST,
            "concepts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "format": {"type": "string", "enum": concept_formats(settings)},
                        "working_title": _STR,
                        "platforms": _STR_LIST,
                        "hook": _STR,
                        "concept": _STR,
                        "outline": _STR_LIST,
                        "why_now": _STR,
                        "production_notes": _STR,
                        "call_to_action": _STR,
                        "effort": {"type": "string", "enum": ["low", "medium", "high"]},
                        "inspired_by": _STR_LIST,
                    },
                    "required": ["format", "working_title", "platforms", "hook", "concept", "outline", "why_now",
                                 "production_notes", "call_to_action", "effort", "inspired_by"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["week_headline", "executive_summary", "youtube_insights", "social_insights", "concepts"],
        "additionalProperties": False,
    }


def synthesise(scored: list[ContentItem], web: list[ContentItem], settings: Settings,
               claude: Claude, week_label: str) -> WeeklySynthesis:
    limit = int(settings.section("report").get("synthesis_context_items", 30))
    social = [i for i in scored if i.platform != "Web"][:limit]
    context = [
        {**i.llm_view(description_chars=300), "virality_score": i.virality_score,
         "relevance_score": i.relevance_score, "key_summary": i.key_summary, "content_angle": i.content_angle}
        for i in social
    ]
    web_view = [{"headline": w.title, "source": w.author, "url": w.url, "summary": w.description,
                 "relevance_score": w.relevance_score} for w in web]
    data = claude.json_call(
        system=synthesis_system(settings),
        prompt=synthesis_prompt(json.dumps(context, ensure_ascii=False, indent=1),
                                json.dumps(web_view, ensure_ascii=False, indent=1), week_label,
                                concept_formats(settings)),
        schema=synthesis_schema(settings),
        effort=settings.section("claude").get("synthesis_effort", "high"),
    )
    result = WeeklySynthesis.model_validate(data)
    if len(result.concepts) > 5:
        result.concepts = result.concepts[:5]
    missing = set(concept_formats(settings)) - {c.format for c in result.concepts}
    if len(result.concepts) < 5 or missing:
        log.warning("Synthesis returned %d concepts; missing formats: %s",
                    len(result.concepts), ", ".join(sorted(missing)) or "none")
    return result
