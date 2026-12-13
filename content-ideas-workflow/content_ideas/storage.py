"""Step C: persist scored items to SQLite (always) and Airtable (optional)."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable

import requests

from .config import Settings
from .models import ContentItem, WeeklySynthesis

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS content_items (
    id              TEXT PRIMARY KEY,
    source_url      TEXT UNIQUE NOT NULL,
    run_date        TEXT NOT NULL,
    first_seen      TEXT NOT NULL,
    platform        TEXT NOT NULL,
    title           TEXT NOT NULL,
    author          TEXT,
    virality_score  INTEGER,
    relevance_score INTEGER,
    thumbnail_url   TEXT,
    key_summary     TEXT,
    content_angle   TEXT,
    views           INTEGER,
    engagement      INTEGER,
    published_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_items_run_date ON content_items(run_date);
CREATE TABLE IF NOT EXISTS weekly_reports (
    run_date    TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    synthesis   TEXT NOT NULL,
    report_path TEXT
);
"""


class SQLiteStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)

    def seen_urls(self) -> set[str]:
        return {row[0] for row in self.conn.execute("SELECT source_url FROM content_items")}

    def upsert_items(self, items: Iterable[ContentItem], run_date: date) -> int:
        rows = [
            (i.id, i.url, run_date.isoformat(), run_date.isoformat(), i.platform, i.title, i.author,
             i.virality_score, i.relevance_score, i.thumbnail_url, i.key_summary, i.content_angle,
             i.views, i.engagement, i.published_at.isoformat() if i.published_at else None)
            for i in items
        ]
        with self.conn:
            self.conn.executemany(
                """INSERT INTO content_items (id, source_url, run_date, first_seen, platform, title, author,
                       virality_score, relevance_score, thumbnail_url, key_summary, content_angle, views,
                       engagement, published_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(source_url) DO UPDATE SET
                       run_date=excluded.run_date, title=excluded.title,
                       virality_score=excluded.virality_score, relevance_score=excluded.relevance_score,
                       thumbnail_url=excluded.thumbnail_url, key_summary=excluded.key_summary,
                       content_angle=excluded.content_angle, views=excluded.views,
                       engagement=excluded.engagement""",
                rows,
            )
        return len(rows)

    def save_report(self, run_date: date, synthesis: WeeklySynthesis, report_path: Path | None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO weekly_reports VALUES (?, ?, ?, ?)",
                (run_date.isoformat(), datetime.now(timezone.utc).isoformat(),
                 synthesis.model_dump_json(), str(report_path) if report_path else None),
            )


class AirtableStore:
    """Upserts records keyed on the "Source URL" field (batches of 10, 5 req/s limit)."""

    API = "https://api.airtable.com/v0"

    def __init__(self, settings: Settings):
        self.token = settings.require_env("AIRTABLE_API_KEY")
        self.base_id = settings.require_env("AIRTABLE_BASE_ID")
        self.table = settings.env("AIRTABLE_TABLE_NAME") or "Content Ideas"
        self.thumbnail_type = settings.section("storage").get("airtable_thumbnail_field_type", "attachment")

    def _fields(self, item: ContentItem, run_date: date) -> dict:
        fields = {
            "Date": run_date.isoformat(),
            "Platform": item.platform,
            "Title": item.title,
            "Virality Score": item.virality_score,
            "Relevance Score": item.relevance_score,
            "Source URL": item.url,
            "Key Summary": item.key_summary,
            "Content Angle": item.content_angle,
            "Author": item.author,
            "Views": item.views,
            "Engagement": item.engagement,
        }
        if item.thumbnail_url:
            fields["Thumbnail"] = ([{"url": item.thumbnail_url}] if self.thumbnail_type == "attachment"
                                   else item.thumbnail_url)
        return {k: v for k, v in fields.items() if v not in (None, "")}

    def upsert_items(self, items: list[ContentItem], run_date: date) -> int:
        url = f"{self.API}/{self.base_id}/{requests.utils.quote(self.table, safe='')}"
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        written = 0
        for start in range(0, len(items), 10):
            chunk = items[start:start + 10]
            body = {
                "performUpsert": {"fieldsToMergeOn": ["Source URL"]},
                "typecast": True,
                "records": [{"fields": self._fields(i, run_date)} for i in chunk],
            }
            resp = requests.patch(url, headers=headers, data=json.dumps(body), timeout=60)
            if resp.status_code == 429:
                time.sleep(30)
                resp = requests.patch(url, headers=headers, data=json.dumps(body), timeout=60)
            if resp.status_code >= 400:
                raise RuntimeError(f"Airtable error {resp.status_code}: {resp.text[:500]}")
            written += len(chunk)
            time.sleep(0.25)
        return written
