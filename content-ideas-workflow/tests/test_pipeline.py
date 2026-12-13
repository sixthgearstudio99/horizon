"""Offline tests: normalisers, filters, and a full pipeline run with stubbed APIs.

No network or API keys needed: Apify, Perplexity and Claude are replaced
with fixtures / a fake client.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from content_ideas import cli, scoring
from content_ideas.config import load_settings
from content_ideas.models import ContentItem
from content_ideas.sources import linkedin, perplexity, youtube
from content_ideas.sources._util import to_int

FIX = Path(__file__).parent / "fixtures"


def load(name: str):
    return json.loads((FIX / name).read_text())


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for var in ("AIRTABLE_API_KEY", "AIRTABLE_BASE_ID", "SMTP_HOST", "REPORT_TO", "REPORT_FROM"):
        monkeypatch.setenv(var, "")
    s = load_settings()
    s.raw["report"]["output_dir"] = str(tmp_path / "output")
    s.raw["storage"]["sqlite_path"] = str(tmp_path / "db.sqlite3")
    return s


# --------------------------------------------------------------- normalisers
def test_to_int_parses_human_numbers():
    assert to_int("1.2M views") == 1_200_000
    assert to_int("45K") == 45_000
    assert to_int("12,345") == 12345
    assert to_int(None) is None


def test_youtube_normalise():
    items = [youtube.normalise(r) for r in load("youtube_items.json")]
    assert items[-1] is None  # no url
    long_form, short, tiny = items[:3]
    assert long_form.platform == "YouTube" and long_form.views == 184000
    assert short.platform == "YouTube Shorts" and short.views == 1_200_000 and short.likes == 45_000
    assert tiny.thumbnail_url.endswith("ghi789XYZ03/hqdefault.jpg")  # derived from id


def test_linkedin_normalise_handles_two_shapes():
    a, b, c = [linkedin.normalise(r) for r in load("linkedin_items.json")]
    assert c is None
    assert a.author == "Jane Producer" and a.engagement == 993
    assert a.title == "We lost a £30k pitch last month."
    assert a.thumbnail_url == "https://media.licdn.com/example.jpg"
    assert b.author == "Sam Cutter" and b.engagement == 44


def test_perplexity_parse_strips_fences():
    trends = perplexity.parse_content(load("perplexity_response.json")["choices"][0]["message"]["content"])
    items = [perplexity.normalise(t) for t in trends]
    assert items[1] is None
    assert items[0].platform == "Web" and items[0].author == "Example News"


def test_thresholds(settings):
    yt = [youtube.normalise(r) for r in load("youtube_items.json")[:3]]
    li = [linkedin.normalise(r) for r in load("linkedin_items.json")[:2]]
    kept = scoring.apply_thresholds(yt + li, settings, previously_seen={yt[0].url})
    titles = {i.title for i in kept}
    assert "Tiny channel upload" not in titles           # < 2,000 views
    assert yt[0].title not in titles                     # seen in an earlier run
    assert li[1].title not in titles                     # 44 < 50 engagements
    assert yt[1].title in titles and li[0].title in titles


# ------------------------------------------------------------- full pipeline
class FakeClaude:
    def __init__(self, *_a, **_k):
        self.calls = []

    def json_call(self, *, system, prompt, schema, effort="medium", max_tokens=32000):
        self.calls.append(effort)
        if "scores" in schema["properties"]:
            ids = [d["id"] for d in json.loads(prompt.split("<items>")[1].split("</items>")[0])]
            return {"scores": [{"id": i, "virality_score": 8, "relevance_score": 9,
                                "key_summary": f"Summary {i}", "content_angle": "Do a BTS version"} for i in ids]}
        fmt = ["short_form_hook", "linkedin_thought_leadership", "youtube_tutorial", "newsletter_highlight",
               "short_form_hook"]
        return {
            "week_headline": "AI-assisted lean shoots are winning",
            "executive_summary": "Lean crews + AI edit tools dominate attention this week.",
            "youtube_insights": ["BTS breakdowns of lean shoots outperform."],
            "linkedin_insights": ["Lost-pitch stories drive comments."],
            "concepts": [{
                "format": f, "working_title": f"Concept {n} <b>&</b>", "platforms": ["LinkedIn"],
                "hook": "We shot this with three people.", "concept": "A concept.", "outline": ["Beat 1", "Beat 2"],
                "why_now": "Because.", "production_notes": "One FX3, one light.", "call_to_action": "Book a call.",
                "effort": "low", "inspired_by": ["https://example.com/a"],
            } for n, f in enumerate(fmt, 1)],
        }


def test_full_pipeline_offline(settings, monkeypatch):
    monkeypatch.setattr(cli, "load_settings", lambda _p=None: settings)
    monkeypatch.setattr(cli, "Claude", FakeClaude)
    monkeypatch.setitem(cli.SOURCES, "youtube", ("youtube", lambda s: [
        i for i in (youtube.normalise(r) for r in load("youtube_items.json")) if i]))
    monkeypatch.setitem(cli.SOURCES, "linkedin", ("linkedin", lambda s: [
        i for i in (linkedin.normalise(r) for r in load("linkedin_items.json")) if i]))

    def broken_web(_s):
        raise RuntimeError("perplexity down")
    monkeypatch.setitem(cli.SOURCES, "web", ("web", broken_web))

    assert cli.main(["--date", "2026-12-13"]) == 0

    out = Path(settings.raw["report"]["output_dir"])
    html = (out / "content-ideas-2026-12-13.html").read_text()
    text = (out / "content-ideas-2026-12-13.txt").read_text()
    assert "AI-assisted lean shoots are winning" in html
    assert "How We Shot a £50k Car Commercial" in html
    assert "Jane Producer" in html
    assert "web ingestion failed: perplexity down" in html          # source failure surfaced, not fatal
    assert "Concept 1 &lt;b&gt;&amp;&lt;/b&gt;" in html             # model output is escaped in HTML
    assert "Concept 1 <b>&</b>" in text                              # ...but not in plain text
    assert html.count("effort") >= 5
    assert (out / "raw-2026-12-13.json").exists()

    # Second run: everything already seen -> nothing new to score.
    assert cli.main(["--date", "2026-12-14", "--from-raw", str(out / "raw-2026-12-13.json")]) == 1


def test_raw_roundtrip(tmp_path):
    item = youtube.normalise(load("youtube_items.json")[0])
    path = tmp_path / "raw.json"
    path.write_text(json.dumps([item.model_dump(mode="json")]))
    [back] = cli.load_raw(str(path))
    assert isinstance(back, ContentItem) and back.views == item.views and back.published_at == item.published_at
