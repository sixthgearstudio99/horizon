"""Stage 6: analytics feedback loop across Instagram, LinkedIn and X.

1. Scrape each enabled account's recent posts with Apify actors (likes, comments, shares, reposts, views).
2. Match each post to the Content Queue record that published it (by post id in the Blotato
   public URL, or caption for LinkedIn, whose share and activity ids differ), so we know its topic
   and format; Claude labels the topics of posts made outside the machine.
3. Store metrics in SQLite and upsert the Airtable "Analytics" table.
4. Rebuild data/performance_profile.json, which Stage 2 scoring and Stage 3 copy read.

A platform whose account isn't configured is skipped with a warning; one that fails doesn't stop
the others.
"""

from __future__ import annotations

import json
import logging
import re
import statistics
from typing import Any, Callable

from . import feedback
from .airtable import Airtable
from .config import ConfigError, Settings
from .llm import Claude
from .prompts import a_kind
from .scoring import topics
from .sources._util import pick, run_actor, to_datetime, to_int
from .storage import SQLiteStore

log = logging.getLogger(__name__)

IG_CODE = re.compile(r"instagram\.com/(?:[^/]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)")
TWEET_ID = re.compile(r"(?:twitter|x)\.com/[^/]+/status(?:es)?/(\d+)")
LI_ID = re.compile(r"(?:activity|share|ugcPost)[:-](\d{10,})")
TIKTOK_ID = re.compile(r"tiktok\.com/.*?/(?:video|photo)/(\d+)")


def shortcode_of(url: str | None) -> str | None:
    m = IG_CODE.search(url or "")
    return m.group(1) if m else None


def post_id_of(platform: str, url: str | None) -> str | None:
    pattern = {"instagram": IG_CODE, "twitter": TWEET_ID, "linkedin": LI_ID, "tiktok": TIKTOK_ID}.get(platform)
    m = pattern.search(url or "") if pattern else None
    return m.group(1) if m else None


def platform_of(url: str | None) -> str | None:
    url = url or ""
    if "instagram.com" in url:
        return "instagram"
    if "linkedin.com" in url:
        return "linkedin"
    if "tiktok.com" in url:
        return "tiktok"
    if "twitter.com" in url or "x.com/" in url:
        return "twitter"
    return None


def _post(platform: str, post_id: str, url: str, fmt: str, caption: Any, published: Any, *,
          likes=None, comments=None, shares=None, reposts=None, views=None) -> dict[str, Any]:
    likes, comments, shares, reposts, views = (to_int(v) for v in (likes, comments, shares, reposts, views))
    when = to_datetime(published)
    return {
        "platform": platform, "post_id": post_id, "post_url": url, "format": fmt, "topic": None,
        "caption": str(caption or "")[:2000], "published_at": when.isoformat() if when else None,
        "likes": likes, "comments": comments, "shares": shares, "reposts": reposts, "views": views,
        "engagement": sum(v or 0 for v in (likes, comments, shares, reposts)),
    }


# ------------------------------------------------------------------ Instagram
def ig_format(raw: dict[str, Any]) -> str:
    kind = str(pick(raw, "type", "productType", default="")).lower()
    if kind in ("sidecar", "carousel", "carousel_album"):
        return "instagram_carousel"
    if kind in ("video", "clips", "reel"):
        return "instagram_reel"
    return "instagram_single"


def normalise_instagram(raw: dict[str, Any]) -> dict[str, Any] | None:
    url = pick(raw, "url", "postUrl")
    code = pick(raw, "shortCode", "shortcode", "code") or shortcode_of(url)
    if not code:
        return None
    return _post("instagram", code, url or f"https://www.instagram.com/p/{code}/", ig_format(raw),
                 pick(raw, "caption", "text"), pick(raw, "timestamp", "takenAt", "date"),
                 likes=pick(raw, "likesCount", "likes", "likeCount"),
                 comments=pick(raw, "commentsCount", "comments", "commentCount"),
                 shares=pick(raw, "sharesCount", "shares", "shareCount"),  # often not exposed by scrapers
                 reposts=pick(raw, "repostsCount", "reshareCount", "repostCount"),
                 views=pick(raw, "videoPlayCount", "videoViewCount", "playCount", "viewsCount"))


def instagram_input(handle: str, cfg: dict[str, Any]) -> dict[str, Any]:
    return {"directUrls": [f"https://www.instagram.com/{handle.lstrip('@')}/"], "resultsType": "posts",
            "resultsLimit": int(cfg.get("results_limit", 50)),
            "onlyPostsNewerThan": f"{int(cfg.get('lookback_days', 90))} days", "addParentData": False}


# ------------------------------------------------------------------ LinkedIn
def normalise_linkedin(raw: dict[str, Any]) -> dict[str, Any] | None:
    url = pick(raw, "linkedinUrl", "postUrl", "url", "shareUrl")
    pid = str(pick(raw, "id", "urn", "entityId", default="") or "")
    pid = post_id_of("linkedin", pid) or post_id_of("linkedin", url) or (pid if pid.isdigit() else None)
    if not url or not pid:
        return None
    reactions = pick(raw, "engagement.likes", "engagement.reactions", "numLikes", "likesCount", "reactionsCount",
                     "totalReactionCount", "stats.total_reactions")
    if isinstance(reactions, list):
        reactions = sum(to_int(r.get("count")) or 0 for r in reactions if isinstance(r, dict))
    return _post("linkedin", pid, url, "linkedin_post",
                 pick(raw, "content", "text", "postText", "commentary"),
                 pick(raw, "postedAt.date", "postedAt.timestamp", "postedAt", "postedDate", "date", "publishedAt"),
                 likes=reactions,
                 comments=pick(raw, "engagement.comments", "numComments", "commentsCount", "stats.comments"),
                 reposts=pick(raw, "engagement.shares", "numShares", "repostsCount", "sharesCount", "stats.reposts"),
                 views=pick(raw, "engagement.impressions", "impressions", "numImpressions"))


def linkedin_input(handle: str, cfg: dict[str, Any]) -> dict[str, Any]:
    return {"targetUrls": [handle], "maxPosts": int(cfg.get("results_limit", 50))}


# ------------------------------------------------------------------ X / Twitter
def normalise_twitter(raw: dict[str, Any]) -> dict[str, Any] | None:
    if raw.get("isRetweet") or raw.get("noResults"):
        return None
    url = pick(raw, "url", "twitterUrl", "tweetUrl")
    pid = str(pick(raw, "id", "id_str", "tweetId", default="") or "") or post_id_of("twitter", url)
    if not pid or not pid.isdigit():
        return None
    return _post("twitter", pid, url or f"https://x.com/i/status/{pid}", "twitter_thread",
                 pick(raw, "text", "fullText", "full_text"), pick(raw, "createdAt", "created_at", "date"),
                 likes=pick(raw, "likeCount", "favoriteCount", "favorite_count", "likes"),
                 comments=pick(raw, "replyCount", "reply_count", "replies"),
                 shares=pick(raw, "quoteCount", "quote_count", "quotes"),
                 reposts=pick(raw, "retweetCount", "retweet_count", "retweets", "repostCount"),
                 views=pick(raw, "viewCount", "views", "view_count"))


def twitter_input(handle: str, cfg: dict[str, Any]) -> dict[str, Any]:
    return {"twitterHandles": [handle.lstrip("@")], "maxItems": int(cfg.get("results_limit", 50)),
            "sort": "Latest"}


# ------------------------------------------------------------------ registry
# platform -> (env var for the account, config key for it, default actor, input builder, normaliser)
PLATFORMS: dict[str, tuple[str, str, str, Callable, Callable]] = {
    "instagram": ("INSTAGRAM_USERNAME", "instagram_username", "apify/instagram-scraper",
                  instagram_input, normalise_instagram),
    "linkedin": ("LINKEDIN_PROFILE_URL", "linkedin_profile_url", "harvestapi/linkedin-profile-posts",
                 linkedin_input, normalise_linkedin),
    "twitter": ("TWITTER_USERNAME", "twitter_username", "apidojo/tweet-scraper",
                twitter_input, normalise_twitter),
}


def scrape(settings: Settings, warnings: list[str] | None = None) -> list[dict[str, Any]]:
    cfg = settings.section("analytics")
    warnings = warnings if warnings is not None else []
    enabled = cfg.get("platforms", ["instagram", "linkedin", "twitter"])
    posts: list[dict[str, Any]] = []
    ran = 0
    for name in enabled:
        if name not in PLATFORMS:
            raise ConfigError(f"Unknown analytics platform {name!r}; use: {', '.join(PLATFORMS)}")
        env_name, cfg_key, default_actor, build_input, normalise = PLATFORMS[name]
        handle = settings.env(env_name) or cfg.get(cfg_key)
        if not handle:
            warnings.append(f"{name} analytics skipped: set {env_name} in .env or analytics.{cfg_key}")
            continue
        pcfg = cfg.get(name, {})  # e.g. [analytics.linkedin] actor_id / actor_input
        actor = pcfg.get("actor_id") or (cfg.get("actor_id") if name == "instagram" else None) or default_actor
        run_input = {**build_input(handle, cfg),
                     **(cfg.get("actor_input", {}) if name == "instagram" else {}), **pcfg.get("actor_input", {})}
        ran += 1
        try:
            raw = run_actor(settings.require_env("APIFY_API_TOKEN"), actor, run_input)
            got = [p for p in (normalise(r) for r in raw) if p]
            log.info("Scraped %d %s posts", len(got), name)
            # Scrapers report problems (private account, wrong handle) as an item with an error field.
            errors = {str(pick(r, "errorDescription", "error")) for r in raw
                      if isinstance(r, dict) and pick(r, "errorDescription", "error")}
            if errors and not got:
                warnings.append(f"{name} analytics found no posts for {handle!r}: {'; '.join(sorted(errors))[:300]}")
                log.warning("%s scraper said: %s", name, "; ".join(sorted(errors))[:300])
            posts += got
        except ConfigError:
            raise
        except Exception as exc:
            log.exception("%s analytics scrape failed", name)
            warnings.append(f"{name} analytics failed: {exc}")
    if not ran:
        raise ConfigError("No social account configured for analytics: " + "; ".join(warnings))
    return posts


# ------------------------------------------------------------------ matching
CAPTION_KEY = 40  # characters of normalised caption used to match LinkedIn posts


def _caption_key(text: str | None) -> str | None:
    norm = re.sub(r"\W+", " ", (text or "").lower()).strip()
    return norm[:CAPTION_KEY] if len(norm) >= 25 else None  # too short to be a safe match


def match_queue(posts: list[dict[str, Any]], queue: list[dict[str, Any]]) -> None:
    """Attach the Content Queue record (topic, format) that published each post."""
    by_id: dict[tuple[str, str], dict] = {}
    by_caption: dict[tuple[str, str], dict] = {}
    from .generation import FORMATS
    for rec in queue:
        url = rec["fields"].get("Post URL")
        # Posts you made yourself may have no Post URL yet: match them by caption on their platform.
        platform = platform_of(url) or FORMATS.get(rec["fields"].get("Format"), {}).get("platform")
        if not platform:
            continue
        pid = post_id_of(platform, url)
        if pid:
            by_id[(platform, pid)] = rec
        caption = _caption_key(rec["fields"].get("Caption"))
        if caption:
            by_caption[(platform, caption)] = rec
    for p in posts:
        rec = by_id.get((p["platform"], p["post_id"])) or by_caption.get((p["platform"], _caption_key(p["caption"])))
        if rec:
            p["content_record_id"] = rec["id"]
            p["topic"] = rec["fields"].get("Topic")
            p["format"] = rec["fields"].get("Format") or p["format"]


def classify_topics(posts: list[dict[str, Any]], settings: Settings, claude: Claude) -> None:
    """Fill `topic` for posts the machine didn't create (organic posts)."""
    todo = [p for p in posts if not p.get("topic") and p.get("caption")]
    if not todo:
        return
    labels = topics(settings)
    schema = {
        "type": "object", "additionalProperties": False, "required": ["posts"],
        "properties": {"posts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["ref", "topic"],
            "properties": {"ref": {"type": "integer"}, "topic": {"type": "string", "enum": labels}}}}},
    }
    payload = json.dumps([{"ref": n, "platform": p["platform"], "caption": p["caption"][:400]}
                          for n, p in enumerate(todo)], ensure_ascii=False)
    result = claude.json_call(
        system=(f"You label social posts from {settings.business.get('name', 'a brand')}, "
                f"{a_kind(settings)}, with one topic each from a fixed list."),
        prompt=f"Label each post's topic.\n<posts>\n{payload}\n</posts>",
        schema=schema, effort="low",
    )
    for r in result.get("posts", []):
        if 0 <= r["ref"] < len(todo):
            todo[r["ref"]]["topic"] = r["topic"]


def analytics_fields(p: dict[str, Any], index: float | None) -> dict[str, Any]:
    return {
        "Post URL": p["post_url"],
        "Platform": {"instagram": "Instagram", "linkedin": "LinkedIn", "twitter": "X"}.get(p["platform"]),
        "Post ID": p["post_id"],
        "Format": p["format"],
        "Topic": p.get("topic"),
        "Source": "Content Machine" if p.get("content_record_id") else "Organic",
        "Content Record ID": p.get("content_record_id"),
        "Caption": p["caption"][:500],
        "Published At": p.get("published_at"),
        "Likes": p.get("likes"),
        "Comments": p.get("comments"),
        "Shares": p.get("shares"),
        "Reposts": p.get("reposts"),
        "Views": p.get("views"),
        "Engagement": p.get("engagement"),
        "Engagement Index": index,
    }


def fetch_analytics(settings: Settings, claude: Claude | None = None, *, at: Airtable | None = None,
                    store: SQLiteStore | None = None, posts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    store = store or SQLiteStore(settings.sqlite_path)
    warnings: list[str] = []
    posts = posts if posts is not None else scrape(settings, warnings)
    log.info("Scraped %d posts in total", len(posts))

    at = at if at is not None else (settings.airtable() if settings.airtable_enabled else None)
    if at is not None:
        queue_t = settings.table("content")
        queue = at.list(queue_t, formula="OR({Post URL}!='',{Status}='Published',{Status}='Ready for Review',"
                                         "{Status}='Approved')")
        match_queue(posts, queue)
        # Posts you published yourself: fill in the link and mark them Published.
        by_id = {r["id"]: r["fields"] for r in queue}
        for p in posts:
            rec = by_id.get(p.get("content_record_id") or "")
            if rec is not None and not rec.get("Post URL"):
                at.update(queue_t, p["content_record_id"], {"Post URL": p["post_url"], "Status": "Published",
                                                            "Published At": p.get("published_at")})
                rec["Post URL"] = p["post_url"]

    if claude is not None and settings.section("analytics").get("classify_organic_posts", True):
        try:
            classify_topics(posts, settings, claude)
        except Exception as exc:
            log.exception("Topic classification failed; continuing without it")
            warnings.append(f"topic classification failed: {exc}")

    store.upsert_metrics([{**p, "shortcode": p["post_id"]} for p in posts])
    history = store.metrics(int(settings.section("analytics").get("profile_window_days", 180)))
    profile = feedback.build_profile([
        {"topic": h["topic"], "format": h["format"], "platform": h.get("platform") or "instagram",
         "engagement": h["engagement"], "caption": h["caption"], "url": h["post_url"]} for h in history])
    feedback.save_profile(settings, profile)

    medians = _format_medians(history)
    if at is not None and posts:
        rows = [analytics_fields(p, round((p["engagement"] or 0) / medians.get(p["format"], 1), 2)) for p in posts]
        try:
            at.upsert(settings.table("analytics"), rows, ["Post URL"])
        except Exception as exc:
            log.exception("Analytics table upsert failed")
            warnings.append(f"Airtable Analytics upsert failed: {exc}")
    by_platform: dict[str, int] = {}
    for p in posts:
        by_platform[p["platform"]] = by_platform.get(p["platform"], 0) + 1
    return {"posts": len(posts), "by_platform": by_platform, "profile_topics": len(profile.get("topics", {})),
            "matched": sum(1 for p in posts if p.get("content_record_id")), "warnings": warnings}


def _format_medians(history: list[dict[str, Any]]) -> dict[str, float]:
    groups: dict[str, list[int]] = {}
    for h in history:
        groups.setdefault(h["format"], []).append(h["engagement"] or 0)
    return {k: max(statistics.median(v), 1) for k, v in groups.items()}
