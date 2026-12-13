"""Offline tests for all five stages and the webhook server.

No network or API keys needed: Apify, Tavily, Perplexity, Kie.ai, Blotato,
Airtable and Claude are replaced with fixtures and in-memory fakes.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from content_ideas import analytics, feedback, generation, pipeline, publishing, scoring, storage
from content_ideas.config import load_settings
from content_ideas.models import ContentItem
from content_ideas.sources import linkedin, perplexity, tavily, youtube
from content_ideas.sources._util import to_int

from fakes import TOPIC, FakeAirtable, FakeBlotato, FakeClaude, FakeKie

FIX = Path(__file__).parent / "fixtures"


def load(name: str):
    return json.loads((FIX / name).read_text())


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for var in ("AIRTABLE_API_KEY", "AIRTABLE_BASE_ID", "SMTP_HOST", "REPORT_TO", "REPORT_FROM",
                "AIRTABLE_TOKEN"):
        monkeypatch.setenv(var, "")
    monkeypatch.setenv("BLOTATO_INSTAGRAM_ACCOUNT_ID", "acc-ig")
    monkeypatch.setenv("BLOTATO_LINKEDIN_ACCOUNT_ID", "acc-li")
    monkeypatch.setenv("BLOTATO_YOUTUBE_ACCOUNT_ID", "acc-yt")
    s = load_settings()
    s.raw["report"]["output_dir"] = str(tmp_path / "output")
    s.raw["storage"]["sqlite_path"] = str(tmp_path / "db.sqlite3")
    s.raw["feedback"]["profile_path"] = str(tmp_path / "profile.json")
    return s


def yt_items():
    return [i for i in (youtube.normalise(r) for r in load("youtube_items.json")) if i]


def li_items():
    return [i for i in (linkedin.normalise(r) for r in load("linkedin_items.json")) if i]


# ======================================================== Stage 1: sources
def test_to_int_parses_human_numbers():
    assert to_int("1.2M views") == 1_200_000
    assert to_int("45K") == 45_000
    assert to_int("12,345") == 12345
    assert to_int(None) is None


def test_youtube_normalise():
    items = [youtube.normalise(r) for r in load("youtube_items.json")]
    assert items[-1] is None
    long_form, short, tiny = items[:3]
    assert long_form.platform == "YouTube" and long_form.views == 184000
    assert short.platform == "YouTube Shorts" and short.views == 1_200_000 and short.likes == 45_000
    assert tiny.thumbnail_url.endswith("ghi789XYZ03/hqdefault.jpg")


def test_linkedin_normalise_handles_two_shapes():
    a, b, c = [linkedin.normalise(r) for r in load("linkedin_items.json")]
    assert c is None
    assert a.author == "Jane Producer" and a.engagement == 993
    assert a.thumbnail_url == "https://media.licdn.com/example.jpg"
    assert b.author == "Sam Cutter" and b.engagement == 44


def test_perplexity_parse_strips_fences():
    trends = perplexity.parse_content(load("perplexity_response.json")["choices"][0]["message"]["content"])
    items = [perplexity.normalise(t) for t in trends]
    assert items[1] is None and items[0].platform == "Web"


def test_tavily_payload_and_normalise(settings):
    payload = tavily.build_payload("AI video tools", settings.section("tavily"))
    assert payload["topic"] == "news" and payload["time_range"] == "day"
    item = tavily.normalise({"title": "New AI NLE", "url": "https://www.example.com/a", "content": "c",
                             "score": 0.9, "published_date": "Fri, 11 Dec 2026 10:00:00 GMT"}, "q")
    assert item.author == "example.com" and item.platform == "Web"


def test_tavily_key_alias(settings, monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setenv("TAVLY_API_KEY", "tvly-x")
    assert settings.require_env("TAVILY_API_KEY") == "tvly-x"


# ======================================================== Stage 2: scoring
def test_thresholds(settings):
    yt, li = yt_items(), li_items()
    kept = scoring.apply_thresholds(yt + li, settings, previously_seen={yt[0].url})
    titles = {i.title for i in kept}
    assert "Tiny channel upload" not in titles and yt[0].title not in titles and li[1].title not in titles
    assert yt[1].title in titles and li[0].title in titles


def test_feedback_boost_changes_score(settings):
    posts = ([{"topic": TOPIC, "format": "instagram_reel", "engagement": 400, "caption": "x", "url": "u"}] * 3
             + [{"topic": "other", "format": "instagram_reel", "engagement": 100, "caption": "y", "url": "v"}] * 3)
    profile = feedback.build_profile(posts)
    feedback.save_profile(settings, profile)
    assert feedback.boost_for(TOPIC, profile, settings) > 0
    assert feedback.boost_for("other", profile, settings) < 0
    assert feedback.boost_for("unknown", profile, settings) == 0

    fc = FakeClaude()
    scored = scoring.score_items(yt_items()[:1], settings, fc)
    # median engagement 250 -> topic index 400/250 = 1.6 -> boost +0.6
    assert scored[0].performance_boost == 0.6
    assert scored[0].score == 9  # 0.4*8 + 0.6*9 = 8.6, + 0.6 boost = 9.2 -> 9
    assert "our_account_performance" in fc.calls[0][2]  # history reached the prompt


def test_sync_trends_never_overwrites_status(settings):
    at = FakeAirtable()
    settings.airtable = lambda: at
    settings.raw["generation"]["auto_approve_min_score"] = 9
    items = scoring.score_items(yt_items()[:2], settings, FakeClaude())
    items[0].score, items[1].score = 9, 6
    stats = storage.sync_trends(settings, items, date(2026, 12, 13))
    assert stats == {"upserted": 2, "created": 2, "auto_approved": 1}
    rows = at.list("Daily Trends")
    assert sorted(r["fields"]["Status"] for r in rows) == ["Approved", "New"]
    rid = next(r["id"] for r in rows if r["fields"]["Status"] == "New")
    at.update("Daily Trends", rid, {"Status": "Rejected"})
    storage.sync_trends(settings, items, date(2026, 12, 14))  # re-sync same URLs
    assert at.get("Daily Trends", rid)["fields"]["Status"] == "Rejected"


# ======================================== Stage 1-2 + digest end to end
def test_daily_then_digest(settings, monkeypatch):
    monkeypatch.setitem(pipeline.SOURCES, "youtube", ("youtube", lambda s: yt_items()))
    monkeypatch.setitem(pipeline.SOURCES, "linkedin", ("linkedin", lambda s: li_items()))

    def broken(_s):
        raise RuntimeError("tavily down")
    monkeypatch.setitem(pipeline.SOURCES, "tavily", ("tavily", broken))
    monkeypatch.setitem(pipeline.SOURCES, "perplexity", ("web", lambda s: [
        i for i in (perplexity.normalise(t) for t in perplexity.parse_content(
            load("perplexity_response.json")["choices"][0]["message"]["content"])) if i]))

    fc = FakeClaude()
    out = pipeline.run_daily(settings, claude=fc, run_date=date(2026, 12, 13))
    assert out["relevant"] == 4 and any("tavily down" in w for w in out["warnings"])
    with pytest.raises(pipeline.NothingToDo):  # same items again -> already seen
        pipeline.run_daily(settings, claude=fc, run_date=date(2026, 12, 13))

    digest = pipeline.run_digest(settings, claude=fc, run_date=date(2026, 12, 13), send_email=False)
    html = Path(digest["report"]).read_text()
    assert "AI-assisted lean shoots are winning" in html
    assert "How We Shot a £50k Car Commercial" in html and "Jane Producer" in html
    assert "Concept 1 &lt;b&gt;&amp;&lt;/b&gt;" in html
    assert "Score 9/10" in html


# ====================================================== Stage 3: generation
def seeded_trend(at: FakeAirtable) -> str:
    return at.create("Daily Trends", [{"Title": "Lean commercial shoots", "Status": "Approved", "Score": 9,
                                       "Source URL": "https://youtube.com/watch?v=abc", "Platform": "YouTube",
                                       "Key Summary": "s", "Content Angle": "a"}])[0]["id"]


def test_create_posts_and_media(settings):
    at = FakeAirtable()
    trend_id = seeded_trend(at)
    summary = generation.create_posts(settings, FakeClaude(), at=at)
    assert summary == {"trends": 1, "posts": 5, "failed": []}
    assert at.get("Daily Trends", trend_id)["fields"]["Status"] == "Generated"

    queue = {r["fields"]["Format"]: r for r in at.list("Content Queue")}
    carousel = queue["instagram_carousel"]["fields"]
    tags = carousel["Hashtags"].split()
    assert tags[:3] == ["#VideoProduction", "#Filmmaking", "#CreativeAgency"]
    assert "#BTS" in tags and "#lightingsetup" in tags and tags.count("#Filmmaking") == 1
    assert "[0-3s] VISUAL: Wide" in queue["instagram_reel"]["fields"]["Video Script"]

    kie = FakeKie()
    media = generation.generate_media(settings, at=at, kie=kie)
    assert media["images"] == 3 + 1 + 1 and not media["failed"]
    slide_prompts = [j.prompt for j in kie.calls[0][0]]
    assert 'reading exactly "Slide 1"' in slide_prompts[0] and "Style:" in slide_prompts[0]
    after = {r["fields"]["Format"]: r["fields"] for r in at.list("Content Queue")}
    assert after["instagram_carousel"]["Status"] == "Media Ready"
    assert len(after["instagram_carousel"]["Media"]) == 3
    assert after["instagram_reel"]["Status"] == "Needs Video"
    assert after["linkedin_post"]["Status"] == "Media Ready"


def test_media_failure_marks_record(settings):
    at = FakeAirtable()
    seeded_trend(at)
    generation.create_posts(settings, FakeClaude(), at=at, formats=["instagram_carousel"])
    out = generation.generate_media(settings, at=at, kie=FakeKie(fail_keys={"slide-2"}))
    rec = at.list("Content Queue")[0]["fields"]
    assert out["failed"] and rec["Status"] == "Failed" and "slide-2: content policy" in rec["Error"]


# ===================================================== Stage 4: publishing
def test_publish_only_approved_and_status_sync(settings):
    at = FakeAirtable()
    seeded_trend(at)
    generation.create_posts(settings, FakeClaude(), at=at)
    generation.generate_media(settings, at=at, kie=FakeKie())
    queue = {r["fields"]["Format"]: r["id"] for r in at.list("Content Queue")}

    bl = FakeBlotato()
    assert publishing.publish(settings, at=at, blotato=bl)["submitted"] == 0  # nothing approved yet

    at.update("Content Queue", queue["instagram_carousel"], {"Status": "Approved"})
    at.update("Content Queue", queue["instagram_reel"], {"Status": "Approved"})  # no video yet
    at.update("Content Queue", queue["linkedin_post"], {"Status": "Approved",
                                                       "Scheduled Time": "2026-12-15T09:30:00.000Z"})
    out = publishing.publish(settings, at=at, blotato=bl)
    assert out["submitted"] == 2 and out["failed"] == [queue["instagram_reel"]]

    ig, li = bl.posts
    assert ig["post"]["accountId"] == "acc-ig" and ig["post"]["target"] == {"targetType": "instagram"}
    assert len(ig["post"]["content"]["mediaUrls"]) == 3 and ig["useNextFreeSlot"] is True
    assert ig["post"]["content"]["text"].endswith("#lightingsetup")
    assert li["scheduledTime"] == "2026-12-15T09:30:00.000Z" and "useNextFreeSlot" not in li
    assert len(li["post"]["content"]["text"].split("\n\n")[-1].split()) == 5  # LinkedIn hashtag cap

    reel = at.get("Content Queue", queue["instagram_reel"])["fields"]
    assert reel["Status"] == "Failed" and "Video URL" in reel["Error"]
    assert at.get("Content Queue", queue["instagram_carousel"])["fields"]["Status"] == "Published"

    # Studio adds the edited reel and re-approves it
    at.update("Content Queue", queue["instagram_reel"], {"Status": "Approved", "Video URL": "https://cdn.x/reel.mp4"})
    publishing.publish(settings, at=at, blotato=bl)
    assert bl.posts[-1]["post"]["target"] == {"targetType": "instagram", "mediaType": "reel"}


def test_youtube_body(settings):
    body = publishing.build_body({"Format": "youtube_short", "Caption": "c", "Hashtags": "#a",
                                  "YouTube Title": "T" * 150}, ["https://v.mp4"], settings)
    t = body["post"]["target"]
    assert t["targetType"] == "youtube" and len(t["title"]) == 100 and t["privacyStatus"] == "public"


def test_publish_single_record_requires_approval(settings):
    at = FakeAirtable()
    rid = at.create("Content Queue", [{"Format": "linkedin_post", "Status": "Media Ready"}])[0]["id"]
    with pytest.raises(ValueError, match="only Approved"):
        publishing.publish(settings, content_record_id=rid, at=at, blotato=FakeBlotato())


# ====================================================== Stage 5: analytics
def test_analytics_feedback_loop(settings):
    at = FakeAirtable()
    at.create("Content Queue", [{"Format": "instagram_carousel", "Topic": TOPIC, "Status": "Published",
                                 "Post URL": "https://www.instagram.com/p/MACHINE1/"}])
    raw = [
        {"shortCode": "MACHINE1", "url": "https://www.instagram.com/p/MACHINE1/", "type": "Sidecar",
         "caption": "BTS", "likesCount": 900, "commentsCount": 80, "timestamp": "2026-12-10T10:00:00.000Z"},
        {"shortCode": "ORGANIC1", "url": "https://www.instagram.com/reel/ORGANIC1/", "type": "Video",
         "caption": "AI edit test", "likesCount": "1.2K", "commentsCount": 40, "videoPlayCount": 30000,
         "timestamp": "2026-12-09T10:00:00.000Z"},
        {"caption": "no shortcode"},
    ]
    posts = [p for p in (analytics.normalise_post(r) for r in raw) if p]
    assert [p["format"] for p in posts] == ["instagram_carousel", "instagram_reel"]
    out = analytics.fetch_analytics(settings, FakeClaude(), at=at, posts=posts,
                                    store=storage.SQLiteStore(settings.sqlite_path))
    assert out == {"posts": 2, "profile_topics": 2, "matched": 1}
    rows = {r["fields"]["Shortcode"]: r["fields"] for r in at.list("Analytics")}
    assert rows["MACHINE1"]["Source"] == "Content Machine" and rows["MACHINE1"]["Topic"] == TOPIC
    assert rows["ORGANIC1"]["Topic"] == "ai_video_tools" and rows["ORGANIC1"]["Views"] == 30000
    profile = feedback.load_profile(settings)
    assert set(profile["topics"]) == {TOPIC, "ai_video_tools"}


def test_shortcode_parsing():
    assert analytics.shortcode_of("https://www.instagram.com/reel/AbC_1-2/?igsh=x") == "AbC_1-2"
    assert analytics.shortcode_of("https://www.instagram.com/sixthgear/p/XyZ/") == "XyZ"
    assert analytics.shortcode_of(None) is None


# ===================================================== webhook server + CLI
def test_webhook_server(settings, monkeypatch):
    from fastapi.testclient import TestClient

    from content_ideas import server

    monkeypatch.setenv("WEBHOOK_SECRET", "s3cret")
    calls = []
    monkeypatch.setattr(pipeline, "run_publish", lambda s, content_record_id=None: calls.append(content_record_id) or {"submitted": 1})
    monkeypatch.setattr(pipeline, "run_analytics", lambda s: (_ for _ in ()).throw(RuntimeError("apify down")))
    client = TestClient(server.create_app(settings))

    assert client.get("/health").json()["ok"] is True
    assert client.post("/webhooks/publish_content", json={}).status_code == 401
    assert client.post("/webhooks/publish_content", headers={"X-Webhook-Secret": "nope"}).status_code == 401

    r = client.post("/webhooks/publish_content?wait=true", headers={"X-Webhook-Secret": "s3cret"},
                    json={"recordId": "rec123"})
    assert r.status_code == 200 and r.json()["result"] == {"submitted": 1} and calls == ["rec123"]

    r = client.post("/webhooks/fetch_analytics", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    import time
    for _ in range(50):
        job = client.get(f"/jobs/{job_id}", headers={"X-Webhook-Secret": "s3cret"}).json()
        if job["status"] not in ("queued", "running"):
            break
        time.sleep(0.05)
    assert job["status"] == "failed" and "apify down" in job["error"]


def test_server_refuses_without_secret(settings, monkeypatch):
    from content_ideas import server
    monkeypatch.setenv("WEBHOOK_SECRET", "")
    with pytest.raises(RuntimeError, match="WEBHOOK_SECRET"):
        server.create_app(settings)


def test_cli_exit_codes(settings, monkeypatch):
    from content_ideas import cli
    monkeypatch.setattr(cli, "load_settings", lambda _p=None: settings)
    monkeypatch.setattr(pipeline, "run_daily", lambda *a, **k: (_ for _ in ()).throw(pipeline.NothingToDo("x")))
    assert cli.main(["daily"]) == cli.EXIT_NOTHING
    monkeypatch.setattr(pipeline, "run_publish", lambda *a, **k: {"submitted": 0, "failed": ["rec1"]})
    assert cli.main(["publish"]) == cli.EXIT_PARTIAL


def test_raw_roundtrip(tmp_path):
    item = yt_items()[0]
    path = tmp_path / "raw.json"
    path.write_text(json.dumps([item.model_dump(mode="json")]))
    [back] = pipeline.load_raw(str(path))
    assert isinstance(back, ContentItem) and back.views == item.views and back.published_at == item.published_at
