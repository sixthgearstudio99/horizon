"""Analytics feedback loop: turn published-post performance into scoring signals.

The analytics stage writes data/performance_profile.json. Scoring reads it to
(1) show Claude which topics and formats have worked on our own account and
(2) nudge the combined score of trends whose topic has a proven track record.
"""

from __future__ import annotations

import json
import logging
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from .config import Settings

log = logging.getLogger(__name__)


def load_profile(settings: Settings) -> dict[str, Any]:
    path = settings.performance_profile_path
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("Could not read %s; ignoring performance history", path)
        return {}


def boost_for(topic: str | None, profile: dict[str, Any], settings: Settings) -> float:
    """Score adjustment in [-max_boost, +max_boost] for a topic."""
    cfg = settings.section("feedback")
    if not cfg.get("enabled", True) or not topic:
        return 0.0
    stats = profile.get("topics", {}).get(topic)
    if not stats or stats.get("posts", 0) < cfg.get("min_posts_per_topic", 3):
        return 0.0
    max_boost = float(cfg.get("max_boost", 1.0))
    # index 1.0 = account average; 2.0 = twice average -> +max_boost
    return round(max(-max_boost, min(max_boost, (stats["index"] - 1.0) * max_boost)), 2)


def prompt_block(profile: dict[str, Any]) -> str:
    """Plain-text summary of what has performed on our account, for prompts."""
    topics = profile.get("topics") or {}
    if not topics:
        return ""
    ranked = sorted(topics.items(), key=lambda kv: kv[1]["index"], reverse=True)
    lines = [f"- {t}: {s['index']:.2f}x account average engagement over {s['posts']} posts" for t, s in ranked]
    formats = profile.get("formats") or {}
    fmt_lines = [f"- {f}: {s['index']:.2f}x over {s['posts']} posts"
                 for f, s in sorted(formats.items(), key=lambda kv: kv[1]["index"], reverse=True)]
    best = profile.get("top_posts", [])[:3]
    best_lines = [f"- \"{p['caption'][:100]}\" ({p['topic']}, {p['engagement']} engagements)" for p in best]
    return (
        "<our_account_performance>\n"
        f"Updated {profile.get('updated_at', '')[:10]}. Topics by engagement index:\n" + "\n".join(lines)
        + ("\nFormats:\n" + "\n".join(fmt_lines) if fmt_lines else "")
        + ("\nBest recent posts:\n" + "\n".join(best_lines) if best_lines else "")
        + "\n</our_account_performance>"
    )


def build_profile(posts: list[dict[str, Any]]) -> dict[str, Any]:
    """posts: dicts with topic, format, engagement (int), caption, url.

    Each post's index = its engagement / median engagement of posts in the same
    format (so Reels aren't compared with single images). A topic's index is
    the mean index of its posts.
    """
    by_format: dict[str, list[int]] = defaultdict(list)
    by_platform: dict[str, list[int]] = defaultdict(list)
    for p in posts:
        by_format[p.get("format") or "unknown"].append(p.get("engagement") or 0)
        by_platform[p.get("platform") or "instagram"].append(p.get("engagement") or 0)
    medians = {f: max(statistics.median(v), 1) for f, v in by_format.items()}
    platform_medians = {k: max(statistics.median(v), 1) for k, v in by_platform.items()}

    topic_idx: dict[str, list[float]] = defaultdict(list)
    format_idx: dict[str, list[float]] = defaultdict(list)
    for p in posts:
        fmt = p.get("format") or "unknown"
        idx = (p.get("engagement") or 0) / medians[fmt]
        topic_idx[p.get("topic") or "unclassified"].append(idx)
        # Formats are compared within their platform (LinkedIn reach differs from Instagram's).
        format_idx[fmt].append((p.get("engagement") or 0) / platform_medians[p.get("platform") or "instagram"])

    def summarise(groups: dict[str, list[float]]) -> dict[str, Any]:
        return {k: {"posts": len(v), "index": round(statistics.mean(v), 3)} for k, v in groups.items()}

    top = sorted(posts, key=lambda p: p.get("engagement") or 0, reverse=True)[:5]
    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "post_count": len(posts),
        "topics": summarise(topic_idx),
        "formats": summarise(format_idx),
        "platforms": {k: {"posts": len(v), "median_engagement": statistics.median(v)}
                      for k, v in by_platform.items()},
        "top_posts": [{"caption": (p.get("caption") or "")[:200], "topic": p.get("topic"),
                       "engagement": p.get("engagement"), "url": p.get("url")} for p in top],
    }


def save_profile(settings: Settings, profile: dict[str, Any]) -> None:
    path = settings.performance_profile_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile, indent=2), encoding="utf-8")
