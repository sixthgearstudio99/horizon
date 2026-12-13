"""LinkedIn ingestion via Apify actors (hashtag search + profile posts)."""

from __future__ import annotations

import logging
from typing import Any

from ..config import Settings
from ..models import ContentItem, stable_id
from ._util import dedupe, first_line, pick, run_actor, to_datetime, to_int

log = logging.getLogger(__name__)


def build_search_input(cfg: dict[str, Any]) -> dict[str, Any]:
    run_input: dict[str, Any] = {
        "searchQueries": cfg.get("hashtags", []),
        "maxPosts": cfg.get("max_posts_per_hashtag", 25),
    }
    run_input.update(cfg.get("search_actor_input", {}))
    return run_input


def build_profile_input(cfg: dict[str, Any]) -> dict[str, Any]:
    run_input: dict[str, Any] = {
        "targetUrls": cfg.get("profiles", []),
        "maxPosts": cfg.get("max_posts_per_profile", 10),
    }
    run_input.update(cfg.get("profile_actor_input", {}))
    return run_input


def _author(raw: dict[str, Any]) -> str:
    name = pick(raw, "author.name", "authorName", "authorFullName", "author.fullName", "actor.name", "author_name")
    if name:
        return str(name)
    first = pick(raw, "author.firstName", "author.first_name", default="")
    last = pick(raw, "author.lastName", "author.last_name", default="")
    return f"{first} {last}".strip()


def normalise(raw: dict[str, Any], source_query: str = "") -> ContentItem | None:
    text = str(pick(raw, "content", "text", "postText", "commentary", "description", default="")).strip()
    url = pick(raw, "linkedinUrl", "postUrl", "url", "link", "shareUrl")
    if not url or not text:
        return None
    reactions = pick(raw, "engagement.likes", "engagement.reactions", "numLikes", "likesCount", "reactionsCount",
                     "totalReactionCount", "stats.total_reactions", "socialActivityCountsInsight.totalReactionCount")
    if isinstance(reactions, list):  # some actors return a per-reaction-type list
        reactions = sum(to_int(r.get("count")) or 0 for r in reactions if isinstance(r, dict))
    return ContentItem(
        id=stable_id(url),
        platform="LinkedIn",
        title=first_line(text),
        url=url,
        author=_author(raw),
        thumbnail_url=pick(raw, "postImages.0.url", "images.0.url", "images.0", "image", "imageUrl",
                           "document.coverPages.0", "postVideo.thumbnailUrl"),
        description=text,
        likes=to_int(reactions),
        comments=to_int(pick(raw, "engagement.comments", "numComments", "commentsCount", "stats.comments")),
        shares=to_int(pick(raw, "engagement.shares", "numShares", "repostsCount", "sharesCount", "stats.reposts")),
        published_at=to_datetime(pick(raw, "postedAt.date", "postedAt.timestamp", "postedAt", "postedDate",
                                      "postedAtISO", "date", "publishedAt", "timeSincePosted")),
        source_query=source_query or str(pick(raw, "query.search", "searchQuery", "query", default="")),
    )


def fetch(settings: Settings) -> list[ContentItem]:
    cfg = settings.section("linkedin")
    token = settings.require_env("APIFY_API_TOKEN")
    items: list[ContentItem] = []
    errors: list[str] = []

    if cfg.get("hashtags"):
        try:
            raw = run_actor(token, cfg["search_actor_id"], build_search_input(cfg))
            items += [i for i in (normalise(r) for r in raw) if i]
        except Exception as exc:  # keep going with profiles
            log.exception("LinkedIn hashtag search failed")
            errors.append(f"hashtag search: {exc}")

    if cfg.get("profiles"):
        try:
            raw = run_actor(token, cfg["profile_actor_id"], build_profile_input(cfg))
            items += [i for i in (normalise(r, "profile") for r in raw) if i]
        except Exception as exc:
            log.exception("LinkedIn profile scrape failed")
            errors.append(f"profile posts: {exc}")

    if errors and not items:
        raise RuntimeError("; ".join(errors))
    return dedupe(items)
