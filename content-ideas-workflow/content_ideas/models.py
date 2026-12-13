"""Shared data models for every pipeline stage."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field

Platform = Literal["YouTube", "YouTube Shorts", "LinkedIn", "Web", "Manual"]


def stable_id(url: str) -> str:
    return hashlib.sha1(url.strip().lower().encode()).hexdigest()[:12]


class ContentItem(BaseModel):
    """One normalised piece of content from any source (Step A output)."""

    id: str
    platform: Platform
    title: str
    url: str
    author: str = ""
    thumbnail_url: str | None = None
    description: str = ""
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    published_at: datetime | None = None
    source_query: str = ""
    # Manual ideas (Airtable form)
    idea_record_id: str | None = None
    submitted_by: str = ""
    preferred_formats: list[str] = []
    collected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # Stage 2 results (filled in by scoring)
    virality_score: int | None = None
    relevance_score: int | None = None
    topic: str = ""
    performance_boost: float = 0.0
    score: int | None = None  # combined "Virality & Relevance Score" (1-10)
    key_summary: str = ""
    content_angle: str = ""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def engagement(self) -> int:
        return sum(v or 0 for v in (self.likes, self.comments, self.shares))

    @property
    def days_since_published(self) -> float | None:
        if not self.published_at:
            return None
        published = self.published_at
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        return max((datetime.now(timezone.utc) - published).total_seconds() / 86400, 0.5)

    @property
    def views_per_day(self) -> float | None:
        days = self.days_since_published
        if self.views is None or days is None:
            return None
        return round(self.views / days, 1)

    @property
    def source_type(self) -> str:
        return "Manual" if self.platform == "Manual" else "Automated"

    @property
    def engagement_rate(self) -> float | None:
        if not self.views:
            return None
        return round(100 * self.engagement / self.views, 2)

    @property
    def priority(self) -> float:
        """Sort key: combined score first, then viral AND relevant beats either alone."""
        return (self.score or 0) * 100 + (self.virality_score or 0) * (self.relevance_score or 0)

    def llm_view(self, description_chars: int = 600) -> dict[str, Any]:
        """Compact representation sent to Claude."""
        data: dict[str, Any] = {
            "id": self.id,
            "platform": self.platform,
            "title": self.title,
            "author": self.author,
            "description": self.description[:description_chars],
            "url": self.url,
        }
        for key in ("views", "likes", "comments", "shares"):
            value = getattr(self, key)
            if value is not None:
                data[key] = value
        if self.published_at:
            data["published"] = self.published_at.date().isoformat()
            data["days_since_published"] = round(self.days_since_published or 0, 1)
        if self.views_per_day is not None:
            data["views_per_day"] = self.views_per_day
        if self.engagement_rate is not None:
            data["engagement_rate_pct"] = self.engagement_rate
        return data


ConceptFormat = Literal[
    "short_form_hook",
    "linkedin_thought_leadership",
    "youtube_tutorial",
    "newsletter_highlight",
]

FORMAT_LABELS: dict[str, str] = {
    "short_form_hook": "Short-form hook",
    "linkedin_thought_leadership": "LinkedIn thought leadership",
    "youtube_tutorial": "YouTube tutorial",
    "newsletter_highlight": "Newsletter highlight",
}


class ContentConcept(BaseModel):
    format: ConceptFormat
    working_title: str
    platforms: list[str]
    hook: str
    concept: str
    outline: list[str]
    why_now: str
    production_notes: str
    call_to_action: str
    effort: Literal["low", "medium", "high"]
    inspired_by: list[str] = []

    @property
    def format_label(self) -> str:
        return FORMAT_LABELS.get(self.format, self.format)


class WeeklySynthesis(BaseModel):
    week_headline: str
    executive_summary: str
    youtube_insights: list[str]
    linkedin_insights: list[str]
    concepts: list[ContentConcept]
