"""Stage orchestration shared by the CLI and the webhook server."""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

from . import analytics, blueprint, emailer, feedback, generation, publishing, report, scoring, storage, synthesis
from .config import ConfigError, Settings
from .llm import Claude
from .models import ContentItem
from .sources import instagram, linkedin, manual, perplexity, tavily, youtube

log = logging.getLogger(__name__)

SOURCES: dict[str, tuple[str, Callable[[Settings], list[ContentItem]]]] = {
    "youtube": ("youtube", youtube.fetch),
    "instagram": ("instagram", instagram.fetch),
    "linkedin": ("linkedin", linkedin.fetch),
    "tavily": ("tavily", tavily.fetch),
    "perplexity": ("web", perplexity.fetch),
    "manual": ("ideas", manual.fetch),
}


class NothingToDo(Exception):
    """Raised when a stage has no input; not an error for schedulers."""


def week_label(run_date: date) -> str:
    start = run_date - timedelta(days=6)
    return f"{start.strftime('%d %b')} – {run_date.strftime('%d %b %Y')}"


def claude_for(settings: Settings) -> Claude:
    return Claude(settings.claude_model)


# ---------------------------------------------------------------- Stage 1-2
def ingest(settings: Settings, selected: list[str], warnings: list[str]) -> list[ContentItem]:
    """A failing source is logged and reported; it never stops the others."""
    items: list[ContentItem] = []
    for name in selected:
        section, fetch = SOURCES[name]
        if not settings.section(section).get("enabled", True):
            log.info("Source %s disabled in config", name)
            continue
        try:
            got = fetch(settings)
            log.info("%s: %d items", name, len(got))
            items += got
        except ConfigError as exc:
            log.error("Source %s skipped: %s", name, exc)
            warnings.append(f"{name} skipped: {exc}")
        except Exception as exc:
            log.exception("Source %s failed", name)
            warnings.append(f"{name} ingestion failed: {exc}")
    seen: set[str] = set()
    return [i for i in items if not (i.id in seen or seen.add(i.id))]


def save_raw(settings: Settings, run_date: date, items: list[ContentItem]) -> Path:
    out = settings.output_dir
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"raw-{run_date.isoformat()}.json"
    path.write_text(json.dumps([i.model_dump(mode="json") for i in items], indent=1), encoding="utf-8")
    return path


def load_raw(path: str) -> list[ContentItem]:
    return [ContentItem.model_validate(d) for d in json.loads(Path(path).read_text(encoding="utf-8"))]


def run_daily(settings: Settings, *, sources: list[str] | None = None, from_raw: str | None = None,
              ingest_only: bool = False, sync_airtable: bool = True, run_date: date | None = None,
              claude: Claude | None = None) -> dict[str, Any]:
    run_date = run_date or date.today()
    warnings: list[str] = []
    if from_raw:
        items = load_raw(from_raw)
    else:
        items = ingest(settings, sources or list(SOURCES), warnings)
        log.info("Raw items saved to %s", save_raw(settings, run_date, items))
    result: dict[str, Any] = {"ingested": len(items), "warnings": warnings}
    if not items:
        raise NothingToDo("No items ingested. " + "; ".join(warnings))
    if ingest_only:
        return result

    db = storage.SQLiteStore(settings.sqlite_path)
    candidates = scoring.apply_thresholds(items, settings, db.seen_urls())
    result["passed_thresholds"] = len(candidates)
    log.info("%d of %d items pass thresholds / are new", len(candidates), len(items))
    if not candidates:
        raise NothingToDo("Nothing new passed the thresholds")

    manual.claim(settings, candidates)
    try:
        scored = scoring.score_items(candidates, settings, claude or claude_for(settings))
    except Exception as exc:
        manual.mark_failed(settings, candidates, str(exc))  # release claimed team ideas
        raise
    keep = scoring.relevant(scored, settings)
    db.upsert_items(scored, run_date)
    result.update(scored=len(scored), relevant=len(keep),
                  team_ideas=sum(1 for i in keep if i.platform == "Manual"))

    if sync_airtable and settings.airtable_enabled and keep:
        try:
            result["airtable"], ids = storage.sync_trends(settings, keep, run_date)
            result["airtable"]["ideas_updated"] = manual.mark_scored(settings, keep, ids)
        except Exception as exc:
            log.exception("Airtable sync failed")
            warnings.append(f"Airtable sync failed: {exc}")
            manual.mark_failed(settings, keep, str(exc))
    log.info("Daily run: %s", {k: v for k, v in result.items() if k != "warnings"})
    return result


# ---------------------------------------------------------------- Stage 3
def run_create_posts(settings: Settings, *, trend_record_id: str | None = None,
                     formats: list[str] | None = None, claude: Claude | None = None) -> dict[str, Any]:
    db = storage.SQLiteStore(settings.sqlite_path)
    return generation.create_posts(settings, claude or claude_for(settings), trend_record_id=trend_record_id,
                                   formats=formats, store=db)


def run_blueprints(settings: Settings, *, trend_record_id: str | None = None,
                   claude: Claude | None = None) -> dict[str, Any]:
    """Stage 3b: Notion Production Blueprint for one idea, or every Generated idea without one."""
    if not (settings.env("NOTION_API_KEY") and settings.env("NOTION_PARENT_PAGE_ID")):
        raise NothingToDo("Notion isn't set up (NOTION_API_KEY / NOTION_PARENT_PAGE_ID); blueprints are optional")
    result = blueprint.generate_blueprints(settings, claude or claude_for(settings),
                                           trend_record_id=trend_record_id)
    if not result["blueprints"] and not result["failed"]:
        raise NothingToDo("No Generated ideas are waiting for a Notion blueprint")
    return result


def run_generate_media(settings: Settings, *, content_record_id: str | None = None) -> dict[str, Any]:
    return generation.generate_media(settings, content_record_id=content_record_id)


# ---------------------------------------------------------------- Stage 4
def run_publish(settings: Settings, *, content_record_id: str | None = None) -> dict[str, Any]:
    return publishing.publish(settings, content_record_id=content_record_id)


def run_digest(settings: Settings, *, run_date: date | None = None, send_email: bool = True,
               days: int = 7, claude: Claude | None = None) -> dict[str, Any]:
    run_date = run_date or date.today()
    label = week_label(run_date)
    db = storage.SQLiteStore(settings.sqlite_path)
    items = scoring.relevant(db.items_since(run_date - timedelta(days=days - 1)), settings)
    if not items:
        raise NothingToDo(f"No relevant trends stored in the last {days} days; run `daily` first")
    web = [i for i in items if i.platform == "Web"]
    result = synthesis.synthesise(items, web, settings, claude or claude_for(settings), label)
    stats = {"ingested": len(db.items_since(run_date - timedelta(days=days - 1))), "relevant": len(items),
             "web": len(web), "social": len(items) - len(web)}
    data = report.build_report_data(settings, run_date, label, result, items, stats, [],
                                    feedback.load_profile(settings))
    html, text = report.render(settings, data)
    path = report.save(settings, data, html, text)
    db.save_report(run_date, result, path)
    out: dict[str, Any] = {"report": str(path), "concepts": len(result.concepts), "emailed": False}
    if send_email and settings.smtp_enabled:
        subject = f"{settings.business.get('name')} content ideas · {label}: {result.week_headline}"
        emailer.send_report(settings, subject, html, text)
        out["emailed"] = True
    return out


# ---------------------------------------------------------------- Stage 5
def run_analytics(settings: Settings, *, claude: Claude | None = None) -> dict[str, Any]:
    return analytics.fetch_analytics(settings, claude or claude_for(settings))
