"""Command line entry point: python -m content_ideas <command> [options]."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime

from . import logs, pipeline
from .config import ConfigError, load_settings

log = logging.getLogger("content_ideas")

EXIT_OK, EXIT_ERROR, EXIT_NOTHING, EXIT_PARTIAL = 0, 1, 3, 2


def _csv(value: str) -> list[str]:
    return [x.strip() for x in value.split(",") if x.strip()]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="content_ideas", description="SixthGear Studios AI content machine")
    p.add_argument("--config", help="Path to config.toml (default: project config.toml)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("daily", help="Stage 1-2: ingest trends, score them, store in Ideas & Trends")
    d.add_argument("--sources", type=_csv, default=list(pipeline.SOURCES),
                   help=f"Comma-separated subset of: {','.join(pipeline.SOURCES)}")
    d.add_argument("--from-raw", metavar="FILE", help="Re-score a saved output/raw-*.json instead of scraping")
    d.add_argument("--ingest-only", action="store_true", help="Scrape and save raw data only (no Claude calls)")
    d.add_argument("--no-airtable", action="store_true", help="Skip the Airtable sync")
    d.add_argument("--date", help="Override the run date (YYYY-MM-DD)")

    c = sub.add_parser("create-posts", help="Stage 3: write platform copy for Approved trends")
    c.add_argument("--trend", metavar="RECORD_ID", help="Only this Ideas & Trends record")
    c.add_argument("--formats", type=_csv, help="Subset of formats (default: generation.formats)")

    b = sub.add_parser("blueprint", help="Stage 3: Notion Production Blueprint (script, shot list, edit guide)")
    b.add_argument("--trend", metavar="RECORD_ID", help="Only this Ideas & Trends record "
                   "(default: every Generated idea without a Notion Blueprint URL)")

    m = sub.add_parser("generate-media", help="Stage 4: render images/carousels for Draft posts via Kie.ai")
    m.add_argument("--record", metavar="RECORD_ID", help="Only this Content Queue record")

    pub = sub.add_parser("publish", help="Stage 5: publish posts whose ready_to_post is POST_NOW via Blotato, sync statuses")
    pub.add_argument("--record", metavar="RECORD_ID", help="Only this Content Queue record")

    g = sub.add_parser("digest", help="Stage 5: weekly HTML digest from the last 7 days of trends")
    g.add_argument("--no-email", action="store_true")
    g.add_argument("--days", type=int, default=7)
    g.add_argument("--date", help="Override the report date (YYYY-MM-DD)")

    sub.add_parser("analytics", help="Stage 6: scrape Instagram/LinkedIn/X metrics, update Analytics + scoring profile")

    sub.add_parser("products", help="Read the Shopify product feed and list what posts can feature")

    sub.add_parser("accounts", help="List the social accounts connected to Blotato (to find account IDs)")

    sa = sub.add_parser("setup-airtable", help="Create the four Airtable tables and their fields (safe to re-run)")
    sa.add_argument("--dry-run", action="store_true", help="Only show what would be created")

    s = sub.add_parser("serve", help="Run the webhook server")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8080)
    return p.parse_args(argv)


def dispatch(args: argparse.Namespace) -> dict:
    settings = load_settings(args.config)
    cmd = args.command
    if cmd == "daily":
        unknown = set(args.sources) - pipeline.SOURCES.keys()
        if unknown:
            raise ConfigError(f"Unknown source(s): {', '.join(sorted(unknown))}")
        return pipeline.run_daily(settings, sources=args.sources, from_raw=args.from_raw,
                                  ingest_only=args.ingest_only, sync_airtable=not args.no_airtable,
                                  run_date=date.fromisoformat(args.date) if args.date else None)
    if cmd == "create-posts":
        return pipeline.run_create_posts(settings, trend_record_id=args.trend, formats=args.formats)
    if cmd == "blueprint":
        return pipeline.run_blueprints(settings, trend_record_id=args.trend)
    if cmd == "generate-media":
        return pipeline.run_generate_media(settings, content_record_id=args.record)
    if cmd == "publish":
        return pipeline.run_publish(settings, content_record_id=args.record)
    if cmd == "digest":
        return pipeline.run_digest(settings, send_email=not args.no_email, days=args.days,
                                   run_date=date.fromisoformat(args.date) if args.date else None)
    if cmd == "analytics":
        return pipeline.run_analytics(settings)
    if cmd == "setup-airtable":
        from .airtable_setup import setup
        return setup(settings, dry_run=args.dry_run)
    if cmd == "products":
        from . import products
        if not settings.section("products").get("enabled", True):
            raise pipeline.NothingToDo("Products are turned off in config.toml [products]")
        got = products.load(settings, refresh=True)
        if not got:
            raise ConfigError(f"No products read from {products.feed_url(settings)}; "
                              "check the website address or set [products] feed_url")
        for prod in got:
            print(f"{prod.title}  ({len(prod.images)} photos)  {prod.url}")
        return {"products": len(got), "feed": products.feed_url(settings)}
    if cmd == "accounts":
        from .generation import FORMATS
        from .publishing import ACCOUNT_ENV, client
        blotato = client(settings)
        platforms = sorted({FORMATS[f]["platform"] for f in settings.section("generation").get("formats", [])
                            if f in FORMATS})
        found = 0
        for platform in platforms:
            accounts = blotato.accounts(platform)
            found += len(accounts)
            for a in accounts:
                print(f"{ACCOUNT_ENV[platform]} = {a.get('id')}   ({a.get('fullname') or a.get('username')})")
            if not accounts:
                print(f"No {platform} account connected in Blotato")
        return {"accounts": found, "platforms": platforms}
    raise ConfigError(f"Unknown command {cmd}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        log_dir = load_settings(args.config).output_dir / "logs"
    except ConfigError:
        log_dir = None
    logs.setup(args.verbose, log_dir)

    if args.command == "serve":
        from .server import serve
        serve(args.config, args.host, args.port)
        return EXIT_OK

    started = datetime.now()
    try:
        result = dispatch(args)
    except ConfigError as exc:
        log.error("%s", exc)
        return EXIT_ERROR
    except pipeline.NothingToDo as exc:
        log.warning("Nothing to do: %s", exc)
        return EXIT_NOTHING
    except Exception:
        log.exception("%s failed", args.command)
        return EXIT_ERROR
    print(json.dumps(result, indent=2, default=str))
    failed = result.get("failed") if isinstance(result, dict) else None
    code = EXIT_PARTIAL if failed or (isinstance(result, dict) and result.get("warnings")) else EXIT_OK
    log.info("%s finished in %.0fs (exit %d)", args.command, (datetime.now() - started).total_seconds(), code)
    return code


if __name__ == "__main__":
    sys.exit(main())
