"""Pipeline orchestration: python -m content_ideas [options]."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from .config import ConfigError, Settings, load_settings
from .llm import Claude
from .models import ContentItem
from .sources import linkedin, perplexity, youtube

log = logging.getLogger("content_ideas")

SOURCES: dict[str, tuple[str, Callable[[Settings], list[ContentItem]]]] = {
    "youtube": ("youtube", youtube.fetch),
    "linkedin": ("linkedin", linkedin.fetch),
    "web": ("web", perplexity.fetch),
}


def week_label(run_date: date) -> str:
    start = run_date - timedelta(days=6)
    return f"{start.strftime('%d %b')} – {run_date.strftime('%d %b %Y')}"


def ingest(settings: Settings, selected: list[str], warnings: list[str]) -> list[ContentItem]:
    """Step A. A failing source is logged and reported, never fatal on its own."""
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
        except ConfigError:
            raise
        except Exception as exc:
            log.exception("Source %s failed", name)
            warnings.append(f"{name} ingestion failed: {exc}")
    return items


def save_raw(settings: Settings, run_date: date, items: list[ContentItem]) -> Path:
    out = settings.output_dir
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"raw-{run_date.isoformat()}.json"
    path.write_text(json.dumps([i.model_dump(mode="json") for i in items], indent=1), encoding="utf-8")
    return path


def load_raw(path: str) -> list[ContentItem]:
    return [ContentItem.model_validate(d) for d in json.loads(Path(path).read_text(encoding="utf-8"))]


def run(args: argparse.Namespace) -> int:
    from . import emailer, report, scoring, storage, synthesis  # imported lazily for fast --help

    settings = load_settings(args.config)
    run_date = date.fromisoformat(args.date) if args.date else date.today()
    label = week_label(run_date)
    warnings: list[str] = []

    # ---- Step A: ingestion ------------------------------------------------
    if args.from_raw:
        items = load_raw(args.from_raw)
        log.info("Loaded %d items from %s", len(items), args.from_raw)
    else:
        items = ingest(settings, args.sources, warnings)
        log.info("Raw items saved to %s", save_raw(settings, run_date, items))
    if not items:
        log.error("No items ingested. %s", "; ".join(warnings))
        return 1
    if args.ingest_only:
        for platform in ("YouTube", "YouTube Shorts", "LinkedIn", "Web"):
            log.info("  %-15s %d", platform, sum(i.platform == platform for i in items))
        return 0

    # ---- Step B: filtering + scoring ---------------------------------------
    db = storage.SQLiteStore(settings.sqlite_path)
    candidates = scoring.apply_thresholds(items, settings, db.seen_urls())
    log.info("%d of %d items pass thresholds / are new", len(candidates), len(items))
    if not candidates:
        log.error("Nothing new passed the thresholds; lower them in config.toml or set skip_previously_seen = false")
        return 1
    claude = Claude(settings.claude_model)
    scored = scoring.score_items(candidates, settings, claude)
    keep = scoring.relevant(scored, settings)
    log.info("%d items scored, %d meet min relevance", len(scored), len(keep))

    # ---- Step C: storage ---------------------------------------------------
    db.upsert_items(scored, run_date)
    log.info("Stored %d records in %s", len(scored), settings.sqlite_path)
    if settings.airtable_enabled and not args.no_airtable:
        try:
            n = storage.AirtableStore(settings).upsert_items(keep, run_date)
            log.info("Upserted %d records to Airtable", n)
        except Exception as exc:
            log.exception("Airtable sync failed")
            warnings.append(f"Airtable sync failed: {exc}")

    # ---- Step D: synthesis + report ----------------------------------------
    web = [i for i in keep if i.platform == "Web"]
    result = synthesis.synthesise(keep, web, settings, claude, label)
    stats = {
        "ingested": len(items),
        "passed_thresholds": len(candidates),
        "scored": len(scored),
        "relevant": len(keep),
    }
    data = report.build_report_data(settings, run_date, label, result, keep, stats, warnings)
    html, text = report.render(settings, data)
    path = report.save(settings, data, html, text)
    db.save_report(run_date, result, path)
    log.info("Report written to %s", path)

    if settings.smtp_enabled and not args.no_email:
        subject = f"{settings.business.get('name')} content ideas · {label}: {result.week_headline}"
        try:
            emailer.send_report(settings, subject, html, text)
        except Exception:
            log.exception("Email delivery failed (report is still saved at %s)", path)
            return 2
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="content_ideas", description="Sixth Gear Studios weekly AI content ideas workflow")
    p.add_argument("--config", help="Path to config.toml (default: project config.toml)")
    p.add_argument("--sources", default="youtube,linkedin,web",
                   type=lambda s: [x.strip() for x in s.split(",") if x.strip()],
                   help="Comma-separated subset of: youtube,linkedin,web")
    p.add_argument("--from-raw", metavar="FILE", help="Skip scraping; reuse a saved output/raw-*.json file")
    p.add_argument("--ingest-only", action="store_true", help="Scrape and save raw data, then stop (no Claude calls)")
    p.add_argument("--no-airtable", action="store_true", help="Do not write to Airtable this run")
    p.add_argument("--no-email", action="store_true", help="Save the report but do not email it")
    p.add_argument("--date", help="Override the run date (YYYY-MM-DD)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    unknown = set(args.sources) - SOURCES.keys()
    if unknown:
        p.error(f"unknown source(s): {', '.join(sorted(unknown))}")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    for noisy in ("httpx", "httpx2", "apify_client", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    started = datetime.now()
    try:
        code = run(args)
    except ConfigError as exc:
        log.error("%s", exc)
        return 1
    log.info("Finished in %.0fs (exit %d)", (datetime.now() - started).total_seconds(), code)
    return code


if __name__ == "__main__":
    sys.exit(main())
