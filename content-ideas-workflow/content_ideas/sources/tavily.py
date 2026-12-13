"""Daily news discovery via the Tavily Search API (POST https://api.tavily.com/search)."""

from __future__ import annotations

import logging
from typing import Any

from ..config import Settings
from ..models import ContentItem, stable_id
from ..net import check, session
from ._util import dedupe, to_datetime

log = logging.getLogger(__name__)

API_URL = "https://api.tavily.com/search"


def build_payload(query: str, cfg: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "query": query,
        "topic": cfg.get("topic", "news"),
        "search_depth": cfg.get("search_depth", "advanced"),
        "time_range": cfg.get("time_range", "day"),
        "max_results": cfg.get("max_results_per_query", 8),
        "include_answer": False,
    }
    if cfg.get("exclude_domains"):
        payload["exclude_domains"] = cfg["exclude_domains"]
    return payload


def normalise(result: dict[str, Any], query: str) -> ContentItem | None:
    url = (result.get("url") or "").strip()
    title = (result.get("title") or "").strip()
    if not url.startswith("http") or not title:
        return None
    domain = url.split("/")[2].removeprefix("www.")
    return ContentItem(
        id=stable_id(url),
        platform="Web",
        title=title,
        url=url,
        author=domain,
        description=(result.get("content") or "").strip(),
        published_at=to_datetime(result.get("published_date")),
        source_query=f"tavily: {query}",
    )


def fetch(settings: Settings) -> list[ContentItem]:
    cfg = settings.section("tavily")
    key = settings.require_env("TAVILY_API_KEY")
    http = session(retry_posts=True)  # search is read-only, safe to retry
    http.headers["Authorization"] = f"Bearer {key}"
    min_score = float(cfg.get("min_result_score", 0.0))
    items: list[ContentItem] = []
    errors: list[str] = []
    for query in cfg.get("queries", []):
        try:
            data = check("Tavily", http.post(API_URL, json=build_payload(query, cfg), timeout=60))
        except Exception as exc:
            log.warning("Tavily query failed (%s): %s", query, exc)
            errors.append(str(exc))
            continue
        for result in data.get("results", []):
            if float(result.get("score") or 0) < min_score:
                continue
            item = normalise(result, query)
            if item:
                items.append(item)
    if errors and not items:
        raise RuntimeError("; ".join(errors[:3]))
    log.info("Tavily returned %d results", len(items))
    return dedupe(items)
