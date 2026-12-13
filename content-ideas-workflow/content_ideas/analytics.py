"""Stage 5: analytics feedback loop.

1. Scrape our Instagram account's recent posts with an Apify actor.
2. Match each post to the Content Queue record that produced it (by shortcode),
   so we know its topic and format; classify organic posts' topics with Claude.
3. Store metrics in SQLite + upsert the Airtable "Analytics" table.
4. Rebuild data/performance_profile.json, which Stage 2 scoring reads.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from . import feedback
from .airtable import Airtable
from .config import ConfigError, Settings
from .llm import Claude
from .scoring import topics
from .sources._util import pick, run_actor, to_datetime, to_int
from .storage import SQLiteStore

log = logging.getLogger(__name__)

SHORTCODE = re.compile(r"instagram\.com/(?:[^/]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)")


def shortcode_of(url: str | None) -> str | None:
    m = SHORTCODE.search(url or "")
    return m.group(1) if m else None


def ig_format(raw: dict[str, Any]) -> str:
    kind = str(pick(raw, "type", "productType", default="")).lower()
    if kind in ("sidecar", "carousel", "carousel_album"):
        return "instagram_carousel"
    if kind in ("video", "clips", "reel"):
        return "instagram_reel"
    return "instagram_single"


def normalise_post(raw: dict[str, Any]) -> dict[str, Any] | None:
    url = pick(raw, "url", "postUrl")
    code = pick(raw, "shortCode", "shortcode", "code") or shortcode_of(url)
    if not code:
        return None
    likes = to_int(pick(raw, "likesCount", "likes", "likeCount"))
    comments = to_int(pick(raw, "commentsCount", "comments", "commentCount"))
    shares = to_int(pick(raw, "sharesCount", "shares", "reshareCount"))  # often not exposed by scrapers
    views = to_int(pick(raw, "videoPlayCount", "videoViewCount", "playCount", "viewsCount"))
    published = to_datetime(pick(raw, "timestamp", "takenAt", "date"))
    return {
        "post_url": url or f"https://www.instagram.com/p/{code}/",
        "shortcode": code,
        "format": ig_format(raw),
        "topic": None,
        "caption": str(pick(raw, "caption", "text", default=""))[:2000],
        "published_at": published.isoformat() if published else None,
        "likes": likes,
        "comments": comments,
        "shares": shares,
        "views": views,
        "engagement": sum(v or 0 for v in (likes, comments, shares)),
    }


def scrape(settings: Settings) -> list[dict[str, Any]]:
    cfg = settings.section("analytics")
    handle = settings.env("INSTAGRAM_USERNAME") or cfg.get("instagram_username")
    if not handle:
        raise ConfigError("Set INSTAGRAM_USERNAME in .env or analytics.instagram_username in config.toml")
    run_input = {
        "directUrls": [f"https://www.instagram.com/{handle.lstrip('@')}/"],
        "resultsType": "posts",
        "resultsLimit": int(cfg.get("results_limit", 50)),
        "onlyPostsNewerThan": f"{int(cfg.get('lookback_days', 90))} days",
        "addParentData": False,
        **cfg.get("actor_input", {}),
    }
    raw = run_actor(settings.require_env("APIFY_API_TOKEN"), cfg.get("actor_id", "apify/instagram-scraper"), run_input)
    return [p for p in (normalise_post(r) for r in raw) if p]


def classify_topics(posts: list[dict[str, Any]], settings: Settings, claude: Claude) -> None:
    """Fill `topic` for posts the machine didn't create (organic posts)."""
    todo = [p for p in posts if not p.get("topic") and p.get("caption")]
    if not todo:
        return
    labels = topics(settings)
    schema = {
        "type": "object", "additionalProperties": False, "required": ["posts"],
        "properties": {"posts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["shortcode", "topic"],
            "properties": {"shortcode": {"type": "string"}, "topic": {"type": "string", "enum": labels}}}}},
    }
    payload = json.dumps([{"shortcode": p["shortcode"], "caption": p["caption"][:400]} for p in todo], ensure_ascii=False)
    result = claude.json_call(
        system="You label Instagram posts from a UK video production studio with one topic each from a fixed list.",
        prompt=f"Label each post's topic.\n<posts>\n{payload}\n</posts>",
        schema=schema, effort="low",
    )
    by_code = {r["shortcode"]: r["topic"] for r in result.get("posts", [])}
    for p in todo:
        p["topic"] = by_code.get(p["shortcode"])


def analytics_fields(p: dict[str, Any], index: float | None) -> dict[str, Any]:
    return {
        "Post URL": p["post_url"],
        "Shortcode": p["shortcode"],
        "Format": p["format"],
        "Topic": p.get("topic"),
        "Source": "Content Machine" if p.get("content_record_id") else "Organic",
        "Content Record ID": p.get("content_record_id"),
        "Caption": p["caption"][:500],
        "Published At": p.get("published_at"),
        "Likes": p.get("likes"),
        "Comments": p.get("comments"),
        "Shares": p.get("shares"),
        "Views": p.get("views"),
        "Engagement": p.get("engagement"),
        "Engagement Index": index,
    }


def fetch_analytics(settings: Settings, claude: Claude | None = None, *, at: Airtable | None = None,
                    store: SQLiteStore | None = None, posts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    store = store or SQLiteStore(settings.sqlite_path)
    posts = posts if posts is not None else scrape(settings)
    log.info("Scraped %d Instagram posts", len(posts))

    at = at if at is not None else (settings.airtable() if settings.airtable_enabled else None)
    if at is not None:  # attach topic/format of posts the machine published
        queue = at.list(settings.table("content"), formula="{Post URL}!=''")
        by_code = {shortcode_of(r["fields"].get("Post URL")): r for r in queue}
        for p in posts:
            rec = by_code.get(p["shortcode"])
            if rec:
                p["content_record_id"] = rec["id"]
                p["topic"] = rec["fields"].get("Topic")
                p["format"] = rec["fields"].get("Format") or p["format"]

    if claude is not None and settings.section("analytics").get("classify_organic_posts", True):
        try:
            classify_topics(posts, settings, claude)
        except Exception:
            log.exception("Topic classification failed; continuing without it")

    store.upsert_metrics([{k: p.get(k) for k in ("post_url", "shortcode", "format", "topic", "caption",
                                                  "published_at", "likes", "comments", "shares", "views",
                                                  "engagement")} for p in posts])
    history = store.metrics(int(settings.section("analytics").get("profile_window_days", 180)))
    profile = feedback.build_profile([
        {"topic": h["topic"], "format": h["format"], "engagement": h["engagement"],
         "caption": h["caption"], "url": h["post_url"]} for h in history])
    feedback.save_profile(settings, profile)

    medians = _format_medians(history)
    if at is not None and posts:
        rows = [analytics_fields(p, round((p["engagement"] or 0) / medians.get(p["format"], 1), 2)) for p in posts]
        at.upsert(settings.table("analytics"), rows, ["Post URL"])
    return {"posts": len(posts), "profile_topics": len(profile.get("topics", {})),
            "matched": sum(1 for p in posts if p.get("content_record_id"))}


def _format_medians(history: list[dict[str, Any]]) -> dict[str, float]:
    import statistics
    groups: dict[str, list[int]] = {}
    for h in history:
        groups.setdefault(h["format"], []).append(h["engagement"] or 0)
    return {k: max(statistics.median(v), 1) for k, v in groups.items()}
