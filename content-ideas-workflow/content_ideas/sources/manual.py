"""Manual ingestion: ideas the team submits through the Airtable form on the "Ideas" table.

Form fields (see README): Idea (title), Brief, Reference URL, Submitted By,
Preferred Formats (multiple select), Status (hidden on the form; blank or "Submitted").

The daily run (or the `ingest_ideas` webhook, fired by an Airtable automation on
form submission) scores new ideas alongside scraped trends, copies them into
"Ideas & Trends", and writes the score and link back onto the Ideas row.
"""

from __future__ import annotations

import logging
from typing import Any

from ..config import Settings
from ..models import ContentItem

log = logging.getLogger(__name__)

NEW_STATUSES = ("", "Submitted")
URL_PREFIX = "airtable://ideas/"


def idea_url(record_id: str) -> str:
    """Stable synthetic key, so the same idea always upserts onto the same row."""
    return f"{URL_PREFIX}{record_id}"


def normalise(rec: dict[str, Any]) -> ContentItem | None:
    f = rec.get("fields", {})
    title = (f.get("Idea") or f.get("Title") or f.get("Name") or "").strip()
    if not title:
        return None
    brief = (f.get("Brief") or f.get("Description") or f.get("Notes") or "").strip()
    ref = (f.get("Reference URL") or "").strip()
    formats = f.get("Preferred Formats") or []
    return ContentItem(
        id=f"idea-{rec['id']}",
        platform="Manual",
        title=title,
        url=idea_url(rec["id"]),
        author=str(f.get("Submitted By") or ""),
        description="\n\n".join(x for x in (brief, f"Reference: {ref}" if ref else "") if x),
        source_query="team idea",
        idea_record_id=rec["id"],
        submitted_by=str(f.get("Submitted By") or ""),
        preferred_formats=formats if isinstance(formats, list) else [formats],
    )


def fetch(settings: Settings) -> list[ContentItem]:
    if not settings.airtable_enabled:
        log.info("Airtable not configured; skipping manual ideas")
        return []
    at = settings.airtable()
    table = settings.table("ideas")
    formula = "OR({Status}='', {Status}='Submitted')"
    records = at.list(table, formula=formula, max_records=int(settings.section("ideas").get("max_per_run", 50)))
    items = [i for i in (normalise(r) for r in records) if i]
    log.info("Manual ideas: %d new", len(items))
    return items


def claim(settings: Settings, items: list[ContentItem]) -> None:
    """Mark ideas as being scored so a parallel run doesn't pick them up too."""
    manual = [i for i in items if i.platform == "Manual" and i.idea_record_id]
    if manual and settings.airtable_enabled:
        settings.airtable().update_many(settings.table("ideas"),
                                        [(i.idea_record_id, {"Status": "Scoring"}) for i in manual])


def mark_scored(settings: Settings, items: list[ContentItem], trend_ids: dict[str, str]) -> int:
    """Write score + link back to each Ideas row."""
    manual = [i for i in items if i.platform == "Manual" and i.idea_record_id]
    if not manual:
        return 0
    updates = [(i.idea_record_id, {
        "Status": "Scored",
        "Score": i.score,
        "Topic": i.topic or None,
        "AI Feedback": i.content_angle or i.key_summary,
        "Pipeline Record ID": trend_ids.get(i.url),
    }) for i in manual]
    settings.airtable().update_many(settings.table("ideas"), updates)
    return len(updates)


def mark_failed(settings: Settings, items: list[ContentItem], error: str) -> None:
    """Put claimed ideas back so the next run retries them."""
    manual = [i for i in items if i.platform == "Manual" and i.idea_record_id]
    if manual and settings.airtable_enabled:
        settings.airtable().update_many(settings.table("ideas"),
                                        [(i.idea_record_id, {"Status": "Submitted", "AI Feedback": f"Error: {error}"[:1000]})
                                         for i in manual])
