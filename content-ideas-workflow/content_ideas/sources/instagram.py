"""Instagram hashtag trends via an Apify actor (default: apify/instagram-scraper).

The same actor the analytics stage uses for our own account, pointed at hashtag pages:
directUrls = https://www.instagram.com/explore/tags/<tag>/ with resultsType "posts".
"""

from __future__ import annotations

import logging
from typing import Any

from ..config import Settings
from ..models import ContentItem, stable_id
from ._util import dedupe, first_line, pick, run_actor, to_datetime, to_int

log = logging.getLogger(__name__)


def tag_url(tag: str) -> str:
    return f"https://www.instagram.com/explore/tags/{tag.strip().lstrip('#').lower()}/"


def build_input(cfg: dict[str, Any]) -> dict[str, Any]:
    run_input: dict[str, Any] = {
        "directUrls": [tag_url(t) for t in cfg.get("hashtags", [])],
        "resultsType": "posts",
        "resultsLimit": int(cfg.get("max_posts_per_hashtag", 10)),
        "addParentData": False,
    }
    run_input.update(cfg.get("actor_input", {}))
    return run_input


def normalise(raw: dict[str, Any]) -> ContentItem | None:
    code = pick(raw, "shortCode", "shortcode", "code")
    url = pick(raw, "url", "postUrl") or (f"https://www.instagram.com/p/{code}/" if code else None)
    if not url:
        return None
    caption = str(pick(raw, "caption", "text", default="")).strip()
    author = str(pick(raw, "ownerUsername", "owner.username", "username", default=""))
    kind = str(pick(raw, "type", "productType", default="")).lower()
    label = {"sidecar": "Carousel", "video": "Reel", "clips": "Reel"}.get(kind, "Post")
    return ContentItem(
        id=stable_id(url),
        platform="Instagram",
        title=first_line(caption) or f"{label} by @{author}",
        url=url,
        author=f"@{author}" if author else "",
        thumbnail_url=pick(raw, "displayUrl", "thumbnailUrl", "images.0"),
        description=f"[{label}] {caption}",
        views=to_int(pick(raw, "videoPlayCount", "videoViewCount", "playCount")),
        likes=to_int(pick(raw, "likesCount", "likes", "likeCount")),
        comments=to_int(pick(raw, "commentsCount", "comments", "commentCount")),
        published_at=to_datetime(pick(raw, "timestamp", "takenAt", "date")),
        source_query=str(pick(raw, "inputUrl", "hashtag", default="")),
    )


def fetch(settings: Settings) -> list[ContentItem]:
    cfg = settings.section("instagram")
    if not cfg.get("hashtags"):
        return []
    token = settings.require_env("APIFY_API_TOKEN")
    raw_items = run_actor(token, cfg.get("actor_id", "apify/instagram-scraper"), build_input(cfg))
    items = [i for i in (normalise(r) for r in raw_items if not r.get("error")) if i]
    return dedupe(items)
