"""Stage 2 storage: scored items to SQLite (always) and the Airtable "Ideas & Trends" table."""

from __future__ import annotations

import logging
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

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
CREATE TABLE IF NOT EXISTS post_metrics (
    post_url     TEXT PRIMARY KEY,
    shortcode    TEXT,
    format       TEXT,
    topic        TEXT,
    caption      TEXT,
    published_at TEXT,
    likes        INTEGER,
    comments     INTEGER,
    shares       INTEGER,
    views        INTEGER,
    engagement   INTEGER,
    updated_at   TEXT NOT NULL
);
"""

# Columns added after v1; created on old databases automatically.
MIGRATIONS = {
    "content_items": {"topic": "TEXT", "score": "INTEGER", "performance_boost": "REAL", "data": "TEXT"},
    "post_metrics": {"platform": "TEXT", "reposts": "INTEGER"},
}
METRIC_COLS = ("post_url", "platform", "shortcode", "format", "topic", "caption", "published_at",
               "likes", "comments", "shares", "reposts", "views", "engagement")


class SQLiteStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            existing = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols.items():
                if col not in existing:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        self.conn.commit()

    # ------------------------------------------------------------ trends
    def seen_urls(self) -> set[str]:
        return {row[0] for row in self.conn.execute("SELECT source_url FROM content_items")}

    def upsert_items(self, items: Iterable[ContentItem], run_date: date) -> int:
        rows = [
            (i.id, i.url, run_date.isoformat(), run_date.isoformat(), i.platform, i.title, i.author,
             i.virality_score, i.relevance_score, i.thumbnail_url, i.key_summary, i.content_angle,
             i.views, i.engagement, i.published_at.isoformat() if i.published_at else None,
             i.topic, i.score, i.performance_boost, i.model_dump_json())
            for i in items
        ]
        with self.conn:
            self.conn.executemany(
                """INSERT INTO content_items (id, source_url, run_date, first_seen, platform, title, author,
                       virality_score, relevance_score, thumbnail_url, key_summary, content_angle, views,
                       engagement, published_at, topic, score, performance_boost, data)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(source_url) DO UPDATE SET
                       run_date=excluded.run_date, title=excluded.title,
                       virality_score=excluded.virality_score, relevance_score=excluded.relevance_score,
                       thumbnail_url=excluded.thumbnail_url, key_summary=excluded.key_summary,
                       content_angle=excluded.content_angle, views=excluded.views,
                       engagement=excluded.engagement, topic=excluded.topic, score=excluded.score,
                       performance_boost=excluded.performance_boost, data=excluded.data""",
                rows,
            )
        return len(rows)

    def items_since(self, since: date) -> list[ContentItem]:
        rows = self.conn.execute(
            "SELECT data FROM content_items WHERE run_date >= ? AND data IS NOT NULL", (since.isoformat(),))
        return [ContentItem.model_validate_json(r[0]) for r in rows]

    def get_item(self, source_url: str) -> ContentItem | None:
        row = self.conn.execute("SELECT data FROM content_items WHERE source_url = ?", (source_url,)).fetchone()
        return ContentItem.model_validate_json(row[0]) if row and row[0] else None

    def save_report(self, run_date: date, synthesis: WeeklySynthesis, report_path: Path | None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO weekly_reports VALUES (?, ?, ?, ?)",
                (run_date.isoformat(), datetime.now(timezone.utc).isoformat(),
                 synthesis.model_dump_json(), str(report_path) if report_path else None),
            )

    # ----------------------------------------------------------- metrics
    def upsert_metrics(self, rows: list[dict]) -> None:
        """rows: dicts with METRIC_COLS keys (`shortcode` holds the platform's post id)."""
        now = datetime.now(timezone.utc).isoformat()
        cols = ", ".join(METRIC_COLS)
        with self.conn:
            self.conn.executemany(
                f"""INSERT INTO post_metrics ({cols}, updated_at)
                   VALUES ({", ".join(":" + c for c in METRIC_COLS)}, :updated_at)
                   ON CONFLICT(post_url) DO UPDATE SET likes=excluded.likes, comments=excluded.comments,
                       shares=excluded.shares, reposts=excluded.reposts, views=excluded.views,
                       engagement=excluded.engagement,
                       platform=COALESCE(excluded.platform, post_metrics.platform),
                       topic=COALESCE(excluded.topic, post_metrics.topic),
                       format=COALESCE(excluded.format, post_metrics.format), updated_at=excluded.updated_at""",
                [{**{c: r.get(c) for c in METRIC_COLS}, "updated_at": now} for r in rows],
            )

    def metrics(self, days: int) -> list[dict]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        cur = self.conn.execute("SELECT * FROM post_metrics WHERE published_at >= ? OR published_at IS NULL", (since,))
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur]


def trend_fields(item: ContentItem, run_date: date, thumbnail_type: str) -> dict:
    fields = {
        "Date": run_date.isoformat(),
        "Platform": item.platform,
        "Title": item.title,
        "Score": item.score,
        "Virality Score": item.virality_score,
        "Relevance Score": item.relevance_score,
        "Performance Boost": item.performance_boost,
        "Topic": item.topic or None,
        "Source URL": item.url,
        "Key Summary": item.key_summary,
        "Content Angle": item.content_angle,
        "Author": item.author,
        "Views": item.views,
        "Engagement": item.engagement,
        "Source Type": item.source_type,
        "Submitted By": item.submitted_by or None,
        "Preferred Formats": item.preferred_formats or None,
        "Idea Record ID": item.idea_record_id,
        "Description": item.description[:5000] if item.platform == "Manual" else None,
    }
    if item.thumbnail_url:
        fields["Thumbnail"] = [{"url": item.thumbnail_url}] if thumbnail_type == "attachment" else item.thumbnail_url
    return {k: v for k, v in fields.items() if v not in ("",)}


def sync_trends(settings: Settings, items: list[ContentItem], run_date: date) -> tuple[dict[str, int], dict[str, str]]:
    """Upsert scored items to "Ideas & Trends".

    New rows get Status New, or Approved when their score reaches
    generation.auto_approve_min_score (team ideas: generation.manual_ideas_status).
    Existing rows keep whatever Status a person has set.
    Returns (stats, {source_url: airtable_record_id}).
    """
    at = settings.airtable()
    table = settings.table("trends")
    gen = settings.section("generation")
    thumb = settings.section("storage").get("airtable_thumbnail_field_type", "attachment")
    threshold = int(gen.get("auto_approve_min_score", 0) or 0)
    manual_status = gen.get("manual_ideas_status", "New")
    records, created = at.upsert(table, [trend_fields(i, run_date, thumb) for i in items], ["Source URL"])

    by_url = {i.url: i for i in items}
    ids = {r["fields"].get("Source URL"): r["id"] for r in records}
    status_updates = []
    approved = 0
    for rec in records:
        if rec["id"] not in created:
            continue  # existing row: never overwrite a human's Status decision
        item = by_url.get(rec["fields"].get("Source URL"))
        if item and item.platform == "Manual":
            status = manual_status
        else:
            status = "Approved" if threshold and item and (item.score or 0) >= threshold else "New"
        approved += status == "Approved"
        status_updates.append((rec["id"], {"Status": status}))
    if status_updates:
        at.update_many(table, status_updates)
    return {"upserted": len(records), "created": len(created), "auto_approved": approved}, ids
