"""Web trend discovery via the Perplexity API (structured JSON output)."""

from __future__ import annotations

import json
import logging
import re
from datetime import date
from typing import Any

import requests

from ..config import Settings
from ..models import ContentItem, stable_id
from ..prompts import a_kind
from ._util import dedupe, to_datetime

log = logging.getLogger(__name__)

API_URL = "https://api.perplexity.ai/chat/completions"

TREND_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "trends": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "headline": {"type": "string"},
                    "summary": {"type": "string"},
                    "source_url": {"type": "string"},
                    "source_name": {"type": "string"},
                    "published_date": {"type": "string"},
                    "category": {"type": "string"},
                    "why_it_matters": {"type": "string"},
                },
                "required": ["headline", "summary", "source_url", "source_name",
                             "published_date", "category", "why_it_matters"],
            },
        }
    },
    "required": ["trends"],
}


def build_payload(settings: Settings) -> dict[str, Any]:
    cfg = settings.section("web")
    biz = settings.business
    topics = "\n".join(f"- {t}" for t in cfg.get("topics", []))
    prompt = (
        f"Today is {date.today().isoformat()}. Find the {cfg.get('max_trends', 10)} most significant, "
        f"genuinely trending news stories, launches and discussions from the past {cfg.get('recency', 'week')} "
        f"across these topics:\n{topics}\n\n"
        f"The reader is {biz.get('name')}, {a_kind(settings)} ({biz.get('location', 'UK')}), focused on: "
        f"{', '.join(biz.get('niche', []))}. Prefer concrete, verifiable items (reveals, launches, "
        "anniversaries, records, events, viral moments) over evergreen advice. "
        "For each item give the original source URL, the publication name, the publication date "
        "(YYYY-MM-DD), a short category label, a 2-3 sentence summary and one sentence on why it matters "
        f"to {biz.get('name')}'s audience. Return JSON only."
    )
    return {
        "model": settings.perplexity_model,
        "messages": [
            {"role": "system", "content": "You are a media-industry research analyst. Be precise and cite real sources."},
            {"role": "user", "content": prompt},
        ],
        "search_recency_filter": cfg.get("recency", "week"),
        "response_format": {"type": "json_schema", "json_schema": {"schema": TREND_SCHEMA}},
        "temperature": 0.2,
    }


def parse_content(content: str) -> list[dict[str, Any]]:
    # Strip any reasoning block or markdown fence the model may wrap round the JSON.
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", content, flags=re.S)
    if fenced:
        content = fenced.group(1)
    data = json.loads(content)
    return data.get("trends", []) if isinstance(data, dict) else data


def normalise(trend: dict[str, Any]) -> ContentItem | None:
    url = (trend.get("source_url") or "").strip()
    headline = (trend.get("headline") or "").strip()
    if not url.startswith("http") or not headline:
        return None
    summary = trend.get("summary", "")
    why = trend.get("why_it_matters", "")
    return ContentItem(
        id=stable_id(url),
        platform="Web",
        title=headline,
        url=url,
        author=trend.get("source_name", ""),
        description=f"{summary}\n\nWhy it matters: {why}".strip(),
        published_at=to_datetime(trend.get("published_date")),
        source_query=trend.get("category", ""),
    )


def fetch(settings: Settings) -> list[ContentItem]:
    key = settings.require_env("PERPLEXITY_API_KEY")
    resp = requests.post(
        API_URL,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json=build_payload(settings),
        timeout=180,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Perplexity API error {resp.status_code}: {resp.text[:500]}")
    body = resp.json()
    trends = parse_content(body["choices"][0]["message"]["content"])
    items = [i for i in (normalise(t) for t in trends) if i]
    log.info("Perplexity returned %d trends", len(items))
    return dedupe(items)
