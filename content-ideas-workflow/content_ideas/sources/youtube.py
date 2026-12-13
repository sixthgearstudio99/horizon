"""YouTube ingestion via an Apify actor (default: streamers/youtube-scraper)."""

from __future__ import annotations

import logging
from typing import Any

from ..config import Settings
from ..models import ContentItem, stable_id
from ._util import dedupe, pick, run_actor, to_datetime, to_int

log = logging.getLogger(__name__)


def build_input(cfg: dict[str, Any]) -> dict[str, Any]:
    run_input: dict[str, Any] = {
        "searchQueries": cfg.get("keywords", []),
        "maxResults": cfg.get("max_results_per_keyword", 15),
        "maxResultsShorts": cfg.get("max_shorts_per_keyword", 10),
        "maxResultStreams": 0,
    }
    run_input.update(cfg.get("actor_input", {}))
    return run_input


def normalise(raw: dict[str, Any]) -> ContentItem | None:
    url = pick(raw, "url", "videoUrl", "link")
    title = pick(raw, "title", "name")
    if not url or not title:
        return None
    video_id = pick(raw, "id", "videoId")
    is_short = "/shorts/" in url or str(pick(raw, "type", default="")).lower() in {"short", "shorts"}
    thumbnail = pick(raw, "thumbnailUrl", "thumbnail", "thumbnails.0.url", "thumbnails.high.url")
    if not thumbnail and video_id:
        thumbnail = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
    return ContentItem(
        id=stable_id(url),
        platform="YouTube Shorts" if is_short else "YouTube",
        title=str(title).strip(),
        url=url,
        author=str(pick(raw, "channelName", "channel.name", "author", "channelTitle", default="")),
        thumbnail_url=thumbnail,
        description=str(pick(raw, "text", "description", "descriptionText", default="")),
        views=to_int(pick(raw, "viewCount", "views", "viewCountText")),
        likes=to_int(pick(raw, "likes", "likeCount")),
        comments=to_int(pick(raw, "commentsCount", "commentCount", "comments")),
        published_at=to_datetime(pick(raw, "date", "uploadDate", "publishedAt", "publishDate")),
        source_query=str(pick(raw, "input", "searchQuery", "fromYTUrl", default="")),
    )


def fetch(settings: Settings) -> list[ContentItem]:
    cfg = settings.section("youtube")
    token = settings.require_env("APIFY_API_TOKEN")
    raw_items = run_actor(token, cfg.get("actor_id", "streamers/youtube-scraper"), build_input(cfg))
    items = [i for i in (normalise(r) for r in raw_items) if i]
    return dedupe(items)
