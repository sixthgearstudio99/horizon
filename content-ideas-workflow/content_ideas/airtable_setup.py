"""`setup-airtable`: create the four tables and every field the machine writes, with the right types.

Uses Airtable's metadata API (the token needs the schema.bases:read and schema.bases:write scopes):
  GET  /v0/meta/bases/{baseId}/tables
  POST /v0/meta/bases/{baseId}/tables                     {"name", "fields": [...]}
  POST /v0/meta/bases/{baseId}/tables/{tableId}/fields    {"name", "type", "options"?}

It only adds what is missing and never changes or deletes existing tables, fields or records, so it
is safe to run again. Formula fields can't be created through the API: the `ready_to_post` formula
is printed for you to add by hand.
"""

from __future__ import annotations

import logging
from typing import Any

from .airtable import API, Airtable
from .config import ConfigError, Settings
from .generation import FORMATS
from .net import APIError, check

log = logging.getLogger(__name__)

READY_FORMULA = ('IF(AND({Status} = "Approved", {Post Date}, NOT(IS_AFTER({Post Date}, NOW()))), '
                 '"POST_NOW", "WAIT")')


def _text(name: str) -> dict:
    return {"name": name, "type": "singleLineText"}


def _long(name: str) -> dict:
    return {"name": name, "type": "multilineText"}


def _url(name: str) -> dict:
    return {"name": name, "type": "url"}


def _num(name: str, precision: int = 0) -> dict:
    return {"name": name, "type": "number", "options": {"precision": precision}}


def _select(name: str, choices: list[str], multiple: bool = False) -> dict:
    return {"name": name, "type": "multipleSelects" if multiple else "singleSelect",
            "options": {"choices": [{"name": c} for c in choices]}}


def _date(name: str) -> dict:
    return {"name": name, "type": "date", "options": {"dateFormat": {"name": "european"}}}


def _datetime(name: str) -> dict:
    return {"name": name, "type": "dateTime", "options": {
        "dateFormat": {"name": "european"}, "timeFormat": {"name": "24hour"}, "timeZone": "Europe/London"}}


def _attachments(name: str) -> dict:
    return {"name": name, "type": "multipleAttachments"}


def schema(settings: Settings) -> dict[str, list[dict]]:
    """Table name -> fields (the first field is the primary field)."""
    topics = settings.section("scoring").get("topics", []) or ["other"]
    labels = [v["label"] for v in FORMATS.values()]
    thumb = (_attachments("Thumbnail")
             if settings.section("storage").get("airtable_thumbnail_field_type", "attachment") == "attachment"
             else _url("Thumbnail"))
    return {
        settings.table("ideas"): [
            _text("Idea"), _long("Brief"), _url("Reference URL"), _text("Submitted By"),
            _select("Preferred Formats", labels, multiple=True),
            _select("Status", ["Submitted", "Scoring", "Scored"]),
            _num("Score"), _select("Topic", topics), _long("AI Feedback"), _text("Pipeline Record ID"),
            _url("Notion Blueprint URL"),
        ],
        settings.table("trends"): [
            _text("Title"),
            _select("Status", ["New", "Approved", "Rejected", "Generating", "Generated", "Error"]),
            _num("Score"), _num("Virality Score"), _num("Relevance Score"), _num("Performance Boost", 2),
            _select("Topic", topics),
            _select("Platform", ["YouTube", "YouTube Shorts", "Instagram", "LinkedIn", "Web", "Manual"]),
            _select("Source Type", ["Automated", "Manual"]), _date("Date"), _text("Source URL"), thumb,
            _long("Key Summary"), _long("Content Angle"), _long("Description"), _long("Error"),
            _text("Author"), _text("Submitted By"), _text("Idea Record ID"),
            _select("Preferred Formats", labels, multiple=True), _num("Views"), _num("Engagement"),
            _url("Notion Blueprint URL"),
        ],
        settings.table("content"): [
            _text("Name"),
            _select("Status", ["Draft", "Rendering", "Ready for Review", "Needs Video", "Approved", "Publishing",
                               "Scheduled", "Published", "Failed"]),
            _datetime("Post Date"),
            _select("Format", list(FORMATS)),
            _select("Platform", sorted({v["platform"] for v in FORMATS.values()})),
            _select("Topic", topics), _long("Hook"), _text("Hook Structure"), _long("Caption"), _long("Hashtags"),
            _long("Call To Action"), _long("Thread"), _long("Angle"), _long("Slides"), _long("Image Prompt"),
            _long("Image Prompts Used"), _url("Product Image URL"), _long("Featured Products"),
            _long("Product URLs"), _num("AI Images"), _long("Video Scenes"), _long("Post Text"),
            _long("How To Post"), _long("Video Script"), _long("Video Prompt"), _text("YouTube Title"),
            _attachments("Media"), _long("Media URLs"), _url("Video URL"), _text("Blotato Submission ID"),
            _url("Post URL"), _datetime("Published At"), _long("Error"), _url("Notion Blueprint URL"),
            _text("Trend Title"), _text("Trend Source URL"), _text("Trend Record ID"),
        ],
        settings.table("analytics"): [
            _text("Post URL"), _select("Platform", ["Instagram", "LinkedIn", "X"]), _text("Post ID"),
            _text("Format"), _select("Topic", topics), _select("Source", ["Content Machine", "Organic"]),
            _text("Content Record ID"), _long("Caption"), _datetime("Published At"),
            _num("Likes"), _num("Comments"), _num("Shares"), _num("Reposts"), _num("Views"), _num("Engagement"),
            _num("Engagement Index", 2),
        ],
    }


def plan(existing: list[dict], wanted: dict[str, list[dict]]) -> tuple[list[tuple], list[tuple]]:
    """Returns (tables_to_create [(name, fields)], fields_to_add [(table_id, table_name, field)])."""
    by_name = {t["name"]: t for t in existing}
    new_tables, new_fields = [], []
    for name, fields in wanted.items():
        table = by_name.get(name)
        if table is None:
            new_tables.append((name, fields))
            continue
        have = {f["name"] for f in table.get("fields", [])}
        new_fields += [(table["id"], name, f) for f in fields if f["name"] not in have]
    return new_tables, new_fields


def setup(settings: Settings, at: Airtable | None = None, dry_run: bool = False) -> dict[str, Any]:
    at = at or settings.airtable()
    meta = f"{API}/meta/bases/{at.base_id}"
    try:
        existing = check("Airtable", at.http.get(f"{meta}/tables", timeout=60)).get("tables", [])
    except APIError as exc:
        if exc.status in (401, 403):
            raise ConfigError("Airtable refused the schema request. Give your token the scopes "
                              "schema.bases:read and schema.bases:write (airtable.com/create/tokens), "
                              "and make sure it has access to this base.") from exc
        raise
    new_tables, new_fields = plan(existing, schema(settings))
    result: dict[str, Any] = {"tables_created": [n for n, _ in new_tables],
                              "fields_added": [f"{t}.{f['name']}" for _, t, f in new_fields], "dry_run": dry_run}
    if not dry_run:
        for name, fields in new_tables:
            at._throttle()
            check("Airtable", at.http.post(f"{meta}/tables", json={"name": name, "fields": fields}, timeout=60))
            log.info("Created table %s (%d fields)", name, len(fields))
        for table_id, name, field in new_fields:
            at._throttle()
            check("Airtable", at.http.post(f"{meta}/tables/{table_id}/fields", json=field, timeout=60))
            log.info("Added field %s.%s", name, field["name"])

    content = settings.table("content")
    has_formula = any(f["name"] == "ready_to_post" for t in existing if t["name"] == content
                      for f in t.get("fields", []))
    if not has_formula:
        result["next_step"] = (f"In the '{content}' table add a Formula field named ready_to_post "
                               f"with this formula: {READY_FORMULA}")
    return result
