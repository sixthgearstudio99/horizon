"""Step D (part 2): render the weekly HTML email (and a plain-text fallback)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .config import PROJECT_ROOT, Settings
from .models import ContentItem, WeeklySynthesis

TEMPLATE_DIR = PROJECT_ROOT / "templates"


@dataclass
class ReportData:
    run_date: date
    week_label: str
    synthesis: WeeklySynthesis
    youtube: list[ContentItem]
    social: list[ContentItem]
    web: list[ContentItem]
    stats: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    performance: dict = field(default_factory=dict)

    STAT_LABELS = {"ingested": "Trends stored", "passed_thresholds": "Passed filters", "scored": "Scored",
                   "relevant": "Relevant", "web": "News items", "social": "Social posts"}

    @property
    def stat_tiles(self) -> list[tuple[str, int]]:
        return [(self.STAT_LABELS.get(k, k.replace("_", " ").title()), v) for k, v in self.stats.items()][:4]

    @property
    def top_topics(self) -> list[tuple[str, dict]]:
        topics = (self.performance or {}).get("topics", {})
        return sorted(topics.items(), key=lambda kv: kv[1]["index"], reverse=True)[:5]


def compact_number(value: int | None) -> str:
    if value is None:
        return "–"
    for limit, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if value >= limit:
            return f"{value / limit:.1f}".rstrip("0").rstrip(".") + suffix
    return str(value)


def score_colour(score: int | None) -> str:
    if (score or 0) >= 8:
        return "#16a34a"
    if (score or 0) >= 6:
        return "#d97706"
    return "#6b7280"


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(TEMPLATE_DIR), autoescape=select_autoescape(["html", "html.j2"]))
    env.filters["compact"] = compact_number
    env.filters["score_colour"] = score_colour
    return env


def build_report_data(settings: Settings, run_date: date, week_label: str, synthesis: WeeklySynthesis,
                      scored: list[ContentItem], stats: dict[str, int], warnings: list[str],
                      performance: dict | None = None) -> ReportData:
    cfg = settings.section("report")
    return ReportData(
        run_date=run_date,
        week_label=week_label,
        synthesis=synthesis,
        youtube=[i for i in scored if i.platform.startswith("YouTube")][: cfg.get("top_youtube", 8)],
        social=[i for i in scored if i.platform in ("Instagram", "LinkedIn")][
            : cfg.get("top_social", cfg.get("top_linkedin", 6))],
        web=[i for i in scored if i.platform == "Web"][: cfg.get("top_web", 6)],
        stats=stats,
        warnings=warnings,
        performance=performance or {},
    )


def render(settings: Settings, data: ReportData) -> tuple[str, str]:
    env = _env()
    context = {"r": data, "business": settings.business}
    html = env.get_template("weekly_report.html.j2").render(**context)
    text = env.get_template("weekly_report.txt.j2").render(**context)
    return html, text


def save(settings: Settings, data: ReportData, html: str, text: str) -> Path:
    out = settings.output_dir
    out.mkdir(parents=True, exist_ok=True)
    stem = f"content-ideas-{data.run_date.isoformat()}"
    (out / f"{stem}.txt").write_text(text, encoding="utf-8")
    path = out / f"{stem}.html"
    path.write_text(html, encoding="utf-8")
    return path
