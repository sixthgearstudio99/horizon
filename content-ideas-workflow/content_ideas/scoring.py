"""Step B: threshold filtering + Claude virality / relevance scoring."""

from __future__ import annotations

import json
import logging
from typing import Any, Iterable

from . import feedback
from .config import Settings
from .llm import Claude
from .models import ContentItem
from .prompts import scoring_system

log = logging.getLogger(__name__)

def topics(settings: Settings) -> list[str]:
    return list(settings.section("scoring").get("topics", [])) or ["general"]


def score_schema(settings: Settings) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "scores": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "virality_score": {"type": "integer"},
                        "relevance_score": {"type": "integer"},
                        "topic": {"type": "string", "enum": topics(settings)},
                        "key_summary": {"type": "string"},
                        "content_angle": {"type": "string"},
                    },
                    "required": ["id", "virality_score", "relevance_score", "topic", "key_summary",
                                 "content_angle"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["scores"],
        "additionalProperties": False,
    }


def combined_score(virality: int, relevance: int, boost: float, settings: Settings) -> int:
    """The single 1-10 "Virality & Relevance Score" stored in Airtable."""
    w = float(settings.section("scoring").get("virality_weight", 0.4))
    return max(1, min(10, round(w * virality + (1 - w) * relevance + boost)))


def passes_threshold(item: ContentItem, thresholds: dict[str, Any]) -> bool:
    if item.platform in ("YouTube", "YouTube Shorts"):
        return (item.views or 0) >= thresholds.get("youtube_min_views", 2000)
    if item.platform == "Instagram":
        return item.engagement >= thresholds.get("instagram_min_likes", 300)
    if item.platform == "LinkedIn":
        return item.engagement >= thresholds.get("linkedin_min_engagement", 50)
    return True  # web trends and team ideas carry no metrics; Claude judges them


def apply_thresholds(items: Iterable[ContentItem], settings: Settings,
                     previously_seen: set[str] | None = None) -> list[ContentItem]:
    thresholds = settings.section("thresholds")
    skip_seen = thresholds.get("skip_previously_seen", True) and previously_seen
    kept = []
    for item in items:
        if skip_seen and item.url in previously_seen:
            continue
        if passes_threshold(item, thresholds):
            kept.append(item)
    return kept


def _clamp(value: Any) -> int:
    try:
        return max(1, min(10, int(value)))
    except (TypeError, ValueError):
        return 1


def score_items(items: list[ContentItem], settings: Settings, claude: Claude) -> list[ContentItem]:
    """Score items in batches. Returns items with scores filled in (unscored ones dropped)."""
    cfg = settings.section("claude")
    batch_size = int(cfg.get("scoring_batch_size", 25))
    profile = feedback.load_profile(settings)
    system = scoring_system(settings, feedback.prompt_block(profile))
    schema = score_schema(settings)
    by_id = {i.id: i for i in items}
    scored: list[ContentItem] = []

    for start in range(0, len(items), batch_size):
        batch = items[start:start + batch_size]
        payload = json.dumps([i.llm_view() for i in batch], ensure_ascii=False, indent=1)
        log.info("Scoring items %d-%d of %d", start + 1, start + len(batch), len(items))
        result = claude.json_call(
            system=system,
            prompt=f"Score these {len(batch)} items:\n<items>\n{payload}\n</items>",
            schema=schema,
            effort=cfg.get("scoring_effort", "low"),
        )
        for row in result.get("scores", []):
            item = by_id.get(row.get("id"))
            if item is None:
                continue
            item.virality_score = _clamp(row.get("virality_score"))
            item.relevance_score = _clamp(row.get("relevance_score"))
            item.topic = row.get("topic", "")
            item.performance_boost = feedback.boost_for(item.topic, profile, settings)
            item.score = combined_score(item.virality_score, item.relevance_score, item.performance_boost, settings)
            item.key_summary = row.get("key_summary", "").strip()
            item.content_angle = row.get("content_angle", "").strip()
            scored.append(item)

    missing = len(items) - len(scored)
    if missing:
        log.warning("%d items came back unscored and were dropped", missing)
    return scored


def relevant(items: Iterable[ContentItem], settings: Settings) -> list[ContentItem]:
    """Items at or above min_relevance. Team-submitted ideas are always kept."""
    floor = settings.section("thresholds").get("min_relevance", 5)
    return sorted((i for i in items if i.platform == "Manual" or (i.relevance_score or 0) >= floor),
                  key=lambda i: i.priority, reverse=True)
