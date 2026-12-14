"""Offline tests for all five stages and the webhook server.

No network or API keys needed: Apify, Tavily, Perplexity, Kie.ai, Blotato,
Airtable and Claude are replaced with fixtures and in-memory fakes.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from content_ideas import (analytics, blueprint, feedback, generation, pipeline, products, publishing, scoring,
                           storage)
from content_ideas.config import ConfigError, load_settings
from content_ideas.models import ContentItem
from content_ideas.sources import instagram, linkedin, perplexity, tavily, youtube
from content_ideas.sources._util import to_int

from fakes import TOPIC, FakeAirtable, FakeBlotato, FakeClaude, FakeKie, FakeNotion

FIX = Path(__file__).parent / "fixtures"
TRENDS, QUEUE = "Ideas & Trends", "Content Queue"


def load(name: str):
    return json.loads((FIX / name).read_text())


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for var in ("AIRTABLE_API_KEY", "AIRTABLE_BASE_ID", "SMTP_HOST", "REPORT_TO", "REPORT_FROM",
                "AIRTABLE_TOKEN"):
        monkeypatch.setenv(var, "")
    monkeypatch.setenv("BLOTATO_API_KEY", "blt_test")
    monkeypatch.setenv("BLOTATO_INSTAGRAM_ACCOUNT_ID", "acc-ig")
    monkeypatch.setenv("BLOTATO_LINKEDIN_ACCOUNT_ID", "acc-li")
    monkeypatch.setenv("BLOTATO_YOUTUBE_ACCOUNT_ID", "acc-yt")
    monkeypatch.setenv("BLOTATO_TWITTER_ACCOUNT_ID", "acc-x")
    monkeypatch.setenv("BLOTATO_TIKTOK_ACCOUNT_ID", "acc-tt")
    for var in ("NOTION_API_KEY", "NOTION_PARENT_PAGE_ID"):
        monkeypatch.setenv(var, "")
    s = load_settings()
    # Exercise every format the machine supports, not just the ones config.toml enables.
    s.raw["generation"]["formats"] = list(generation.FORMATS)
    s.raw["report"]["output_dir"] = str(tmp_path / "output")
    s.raw["storage"]["sqlite_path"] = str(tmp_path / "db.sqlite3")
    s.raw["feedback"]["profile_path"] = str(tmp_path / "profile.json")
    s.raw["products"]["enabled"] = False  # tests that need a catalogue use the `catalogue` fixture
    s.raw["video"]["enabled"] = False     # the automatic-video test turns it on
    # Most tests exercise the Blotato + AI-image path; the manual-posting tests switch these back.
    s.raw["media"]["ai_images"] = True
    s.raw["publishing"]["mode"] = "blotato"
    # Most tests use the formula field and a human approval; the auto-posting test switches these on.
    s.raw["publishing"].update(auto_publish=False, schedule_ahead_hours=0,
                               ready_formula="{ready_to_post}='POST_NOW'")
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
    stats, ids = storage.sync_trends(settings, items, date(2026, 12, 13))
    assert stats == {"upserted": 2, "created": 2, "auto_approved": 1}
    assert set(ids) == {i.url for i in items}
    rows = at.list(TRENDS)
    assert sorted(r["fields"]["Status"] for r in rows) == ["Approved", "New"]
    rid = next(r["id"] for r in rows if r["fields"]["Status"] == "New")
    at.update(TRENDS, rid, {"Status": "Rejected"})
    storage.sync_trends(settings, items, date(2026, 12, 14))  # re-sync same URLs
    assert at.get(TRENDS, rid)["fields"]["Status"] == "Rejected"


# ============================================ Stage 1: manual (form) ideas
def test_manual_ideas_are_scored_and_written_back(settings, monkeypatch):
    at = FakeAirtable()
    monkeypatch.setenv("AIRTABLE_API_KEY", "pat")
    monkeypatch.setenv("AIRTABLE_BASE_ID", "app")
    settings.airtable = lambda: at
    idea_id = at.create("Ideas", [{"Idea": "Film our kit room tour", "Brief": "Show the FX3 rig.",
                                   "Submitted By": "Josh", "Preferred Formats": ["Instagram Reel", "X Thread"]}])[0]["id"]
    at.create("Ideas", [{"Idea": "Already done", "Status": "Scored"}])

    out = pipeline.run_daily(settings, sources=["manual"], claude=FakeClaude(), run_date=date(2026, 12, 13))
    assert out["team_ideas"] == 1 and out["airtable"]["ideas_updated"] == 1

    idea = at.get("Ideas", idea_id)["fields"]
    assert idea["Status"] == "Scored" and idea["Score"] == 9 and idea["Pipeline Record ID"]
    trend = at.get(TRENDS, idea["Pipeline Record ID"])["fields"]
    assert trend["Source Type"] == "Manual" and trend["Status"] == "Approved"  # manual_ideas_status
    assert trend["Idea Record ID"] == idea_id and "FX3" in trend["Description"]

    # Copy generation honours the idea's Preferred Formats and passes the brief to Claude
    fc = FakeClaude()
    summary = generation.create_posts(settings, fc, at=at)
    assert summary["posts"] == 2
    assert {r["fields"]["Format"] for r in at.list(QUEUE)} == {"instagram_reel", "twitter_thread"}


def test_manual_ideas_released_when_scoring_fails(settings, monkeypatch):
    at = FakeAirtable()
    monkeypatch.setenv("AIRTABLE_API_KEY", "pat")
    monkeypatch.setenv("AIRTABLE_BASE_ID", "app")
    settings.airtable = lambda: at
    idea_id = at.create("Ideas", [{"Idea": "A thing", "Status": "Submitted"}])[0]["id"]

    class Broken(FakeClaude):
        def json_call(self, **kw):
            raise RuntimeError("overloaded")
    with pytest.raises(RuntimeError):
        pipeline.run_daily(settings, sources=["manual"], claude=Broken(), run_date=date(2026, 12, 13))
    idea = at.get("Ideas", idea_id)["fields"]
    assert idea["Status"] == "Submitted" and "overloaded" in idea["AI Feedback"]


# ======================================== Stage 1-2 + digest end to end
IG_RAW = [
    {"shortCode": "TREND1", "url": "https://www.instagram.com/p/TREND1/", "type": "Sidecar",
     "caption": "Every generation of the 911, ranked\nWhich is yours?", "ownerUsername": "aircooled.daily",
     "likesCount": 5400, "commentsCount": 310, "displayUrl": "https://cdn.ig/1.jpg",
     "timestamp": "2026-12-11T09:00:00.000Z"},
    {"shortCode": "QUIET1", "url": "https://www.instagram.com/p/QUIET1/", "type": "Image",
     "caption": "My car", "ownerUsername": "someone", "likesCount": 12, "commentsCount": 1},
    {"error": "no_items", "errorDescription": "Empty or private data"},
]


def test_instagram_hashtag_source(settings, monkeypatch):
    calls = []
    monkeypatch.setenv("APIFY_API_TOKEN", "t")
    monkeypatch.setattr(instagram, "run_actor", lambda token, actor, run_input: calls.append((actor, run_input)) or IG_RAW)
    items = instagram.fetch(settings)
    actor, run_input = calls[0]
    assert actor == "apify/instagram-scraper" and run_input["resultsType"] == "posts"
    assert "https://www.instagram.com/explore/tags/porsche911/" in run_input["directUrls"]
    assert [i.platform for i in items] == ["Instagram", "Instagram"]
    top = items[0]
    assert top.title == "Every generation of the 911, ranked" and top.author == "@aircooled.daily"
    assert top.engagement == 5710 and top.description.startswith("[Carousel]")
    kept = scoring.apply_thresholds(items, settings)
    assert [i.url for i in kept] == ["https://www.instagram.com/p/TREND1/"]


def test_daily_then_digest(settings, monkeypatch):
    settings.raw["web"]["enabled"] = True  # off in the shipped config to save cost
    settings.raw["linkedin"]["enabled"] = True  # off in the shipped config; still supported
    monkeypatch.setitem(pipeline.SOURCES, "youtube", ("youtube", lambda s: yt_items()))
    monkeypatch.setitem(pipeline.SOURCES, "linkedin", ("linkedin", lambda s: li_items()))
    monkeypatch.setitem(pipeline.SOURCES, "instagram", ("instagram", lambda s: [
        i for i in (instagram.normalise(r) for r in IG_RAW if not r.get("error")) if i]))

    def broken(_s):
        raise RuntimeError("tavily down")
    monkeypatch.setitem(pipeline.SOURCES, "tavily", ("tavily", broken))
    monkeypatch.setitem(pipeline.SOURCES, "perplexity", ("web", lambda s: [
        i for i in (perplexity.normalise(t) for t in perplexity.parse_content(
            load("perplexity_response.json")["choices"][0]["message"]["content"])) if i]))

    fc = FakeClaude()
    out = pipeline.run_daily(settings, claude=fc, run_date=date(2026, 12, 13))
    assert out["relevant"] == 5 and any("tavily down" in w for w in out["warnings"])
    with pytest.raises(pipeline.NothingToDo):  # same items again -> already seen
        pipeline.run_daily(settings, claude=fc, run_date=date(2026, 12, 13))

    digest = pipeline.run_digest(settings, claude=fc, run_date=date(2026, 12, 13), send_email=False)
    html = Path(digest["report"]).read_text()
    assert "AI-assisted lean shoots are winning" in html
    assert "How We Shot a £50k Car Commercial" in html and "Jane Producer" in html
    assert "Trending on Instagram" in html and "@aircooled.daily" in html
    assert "Concept 1 &lt;b&gt;&amp;&lt;/b&gt;" in html
    assert "Score 9/10" in html


# ====================================================== Stage 3: generation
def seeded_trend(at: FakeAirtable) -> str:
    return at.create(TRENDS, [{"Title": "Lean commercial shoots", "Status": "Approved", "Score": 9,
                               "Source URL": "https://youtube.com/watch?v=abc", "Platform": "YouTube",
                               "Key Summary": "s", "Content Angle": "a"}])[0]["id"]


def test_create_posts_and_media(settings):
    at = FakeAirtable()
    trend_id = seeded_trend(at)
    summary = generation.create_posts(settings, FakeClaude(), at=at)
    assert summary == {"trends": 1, "posts": 9, "failed": [], "trend_ids": [trend_id]}
    assert at.get(TRENDS, trend_id)["fields"]["Status"] == "Generated"

    queue = {r["fields"]["Format"]: r for r in at.list(QUEUE)}
    carousel = queue["instagram_carousel"]["fields"]
    tags = carousel["Hashtags"].split()
    assert tags[:3] == ["#SixthGearStudios", "#ArtForTheDriven", "#AutomotiveArt"]
    assert "#aircooled" in tags and "#carart" in tags and len([t for t in tags if t.lower() == "#automotiveart"]) == 1
    assert "Featured Products" not in carousel  # no catalogue in this test
    assert "[0-3s] VISUAL: Wide  [AI image: a 993 at dawn]" in queue["instagram_reel"]["fields"]["Video Script"]
    assert carousel["Hook Structure"] == "Contrarian take"
    assert queue["twitter_thread"]["fields"]["Thread"].count("---") == 2
    assert queue["youtube_long"]["fields"]["YouTube Title"]

    kie = FakeKie()
    media = generation.generate_media(settings, at=at, kie=kie)
    assert media["images"] == 3 + 3 + 1 + 1 and not media["failed"]
    slide_prompts = [j.prompt for j in kie.calls[0][0]]
    assert 'reading exactly "Slide 1"' in slide_prompts[0] and "Style:" in slide_prompts[0]
    after = {r["fields"]["Format"]: r["fields"] for r in at.list(QUEUE)}
    assert after["instagram_carousel"]["Status"] == "Ready for Review"
    assert len(after["instagram_carousel"]["Media"]) == 3 and after["instagram_carousel"]["AI Images"] == 3
    assert after["tiktok_slideshow"]["Status"] == "Ready for Review"
    slideshow_jobs = next(jobs for jobs, _ in kie.calls if jobs[0].aspect_ratio == "9:16")
    assert len(slideshow_jobs) == 3
    assert after["instagram_reel"]["Status"] == "Needs Video"
    assert after["youtube_long"]["Status"] == "Needs Video"
    assert after["tiktok_video"]["Status"] == "Needs Video"
    assert after["linkedin_post"]["Status"] == "Ready for Review"
    assert after["twitter_thread"]["Status"] == "Ready for Review"  # text only, no render


def test_auto_publish_sets_post_date(settings):
    at = FakeAirtable()
    seeded_trend(at)
    settings.raw["publishing"]["auto_publish"] = True
    generation.create_posts(settings, FakeClaude(), at=at, formats=["linkedin_post"])
    generation.generate_media(settings, at=at, kie=FakeKie())
    rec = at.list(QUEUE)[0]["fields"]
    assert rec["Status"] == "Approved" and rec["Post Date"]


def test_media_failure_marks_record(settings):
    at = FakeAirtable()
    seeded_trend(at)
    generation.create_posts(settings, FakeClaude(), at=at, formats=["instagram_carousel"])
    out = generation.generate_media(settings, at=at, kie=FakeKie(fail_keys={"slide-2"}))
    rec = at.list(QUEUE)[0]["fields"]
    assert out["failed"] and rec["Status"] == "Failed" and "slide-2: content policy" in rec["Error"]


# ================================================= Stage 3b: Notion blueprint
def test_notion_blueprint_written_back_everywhere(settings, monkeypatch):
    monkeypatch.setenv("NOTION_API_KEY", "ntn_test")
    monkeypatch.setenv("NOTION_PARENT_PAGE_ID", "db123")
    at = FakeAirtable()
    idea_id = at.create("Ideas", [{"Idea": "Kit room tour"}])[0]["id"]
    trend_id = seeded_trend(at)
    at.update(TRENDS, trend_id, {"Idea Record ID": idea_id})
    generation.create_posts(settings, FakeClaude(), at=at, formats=["instagram_reel", "linkedin_post"])

    fake = FakeNotion()
    out = blueprint.generate_blueprints(settings, FakeClaude(), at=at,
                                        notion=blueprint.NotionBlueprints(settings, client=fake))
    assert out["blueprints"] == 1 and not out["failed"]
    url = out["urls"][0]
    assert at.get(TRENDS, trend_id)["fields"]["Notion Blueprint URL"] == url
    assert at.get("Ideas", idea_id)["fields"]["Notion Blueprint URL"] == url
    assert all(r["fields"]["Notion Blueprint URL"] == url for r in at.list(QUEUE))

    page = fake.created[0]
    assert page["parent"] == {"type": "data_source_id", "data_source_id": "ds-1"}
    props = page["properties"]
    assert props["Name"]["title"][0]["text"]["content"] == "Three-Person Shoot"
    assert props["Status"] == {"status": {"name": "Pre-production"}}
    assert {o["name"] for o in props["Formats"]["multi_select"]} == {"instagram_reel", "linkedin_post"}
    assert props["Airtable Record ID"]["rich_text"][0]["text"]["content"] == trend_id

    blocks = page["children"] + [b for _, chunk in fake.appended for b in chunk]
    assert len(page["children"]) <= 100 and all(len(c) <= 100 for _, c in fake.appended)
    kinds = {b["type"] for b in blocks}
    assert {"heading_2", "table", "code", "to_do"} <= kinds
    for b in blocks:  # Notion rejects rich_text items over 2000 chars and tables over 100 rows
        body = b[b["type"]]
        assert all(len(t["text"]["content"]) <= 2000 for t in body.get("rich_text", []))
        if b["type"] == "table":
            assert len(body["children"]) <= 100
    text = json.dumps(blocks)
    for heading in ("Script", "Shot list", "Editing guidelines"):
        assert heading.lower() in text.lower()

    # Already has a blueprint -> nothing to do
    real = blueprint.NotionBlueprints
    monkeypatch.setattr(blueprint, "NotionBlueprints", lambda s: real(s, client=fake))
    settings.airtable = lambda: at
    with pytest.raises(pipeline.NothingToDo):
        pipeline.run_blueprints(settings, claude=FakeClaude())


def test_notion_parent_page_fallback(settings, monkeypatch):
    monkeypatch.setenv("NOTION_API_KEY", "ntn_test")
    monkeypatch.setenv("NOTION_PARENT_PAGE_ID", "page123")
    at = FakeAirtable()
    trend_id = seeded_trend(at)
    fake = FakeNotion(is_database=False)
    out = blueprint.generate_blueprints(settings, FakeClaude(), trend_record_id=trend_id, at=at,
                                        notion=blueprint.NotionBlueprints(settings, client=fake))
    assert out["blueprints"] == 1
    page = fake.created[0]
    assert page["parent"] == {"type": "page_id", "page_id": "page123"}
    assert list(page["properties"]) == ["title"]


def test_notion_failure_recorded(settings, monkeypatch):
    monkeypatch.setenv("NOTION_API_KEY", "ntn_test")
    monkeypatch.setenv("NOTION_PARENT_PAGE_ID", "db123")
    at = FakeAirtable()
    trend_id = seeded_trend(at)
    fake = FakeNotion()
    fake.pages.create = lambda **kw: (_ for _ in ()).throw(RuntimeError("validation_error"))
    out = blueprint.generate_blueprints(settings, FakeClaude(), trend_record_id=trend_id, at=at,
                                        notion=blueprint.NotionBlueprints(settings, client=fake))
    assert out["failed"] == [trend_id]
    assert "validation_error" in at.get(TRENDS, trend_id)["fields"]["Error"]


# ============================================ Stage 5: formula-driven publishing
PAST, FUTURE = "2026-01-01T09:00:00.000Z", "2099-01-01T09:00:00.000Z"


def queue_with_posts(settings):
    at = FakeAirtable()
    seeded_trend(at)
    generation.create_posts(settings, FakeClaude(), at=at)
    generation.generate_media(settings, at=at, kie=FakeKie())
    return at, {r["fields"]["Format"]: r["id"] for r in at.list(QUEUE)}


def approve(at, rid, post_date=PAST, **extra):
    """Mimic the Airtable formula field ready_to_post for the fake."""
    ready = "POST_NOW" if post_date and post_date <= "2027" else "WAIT"
    at.update(QUEUE, rid, {"Status": "Approved", "Post Date": post_date, "ready_to_post": ready, **extra})


def test_publish_only_post_now_records(settings):
    at, queue = queue_with_posts(settings)
    bl = FakeBlotato()
    assert publishing.publish(settings, at=at, blotato=bl)["submitted"] == 0  # nothing approved yet

    approve(at, queue["instagram_carousel"])
    approve(at, queue["instagram_reel"])  # no video yet
    approve(at, queue["linkedin_post"])
    approve(at, queue["twitter_thread"])
    approve(at, queue["instagram_single"], post_date=FUTURE)  # WAIT
    out = publishing.publish(settings, at=at, blotato=bl)
    assert out["submitted"] == 3 and out["failed"] == [queue["instagram_reel"]]

    ig, li, x = bl.posts
    assert ig["post"]["accountId"] == "acc-ig" and ig["post"]["target"] == {"targetType": "instagram"}
    assert len(ig["post"]["content"]["mediaUrls"]) == 3
    assert "scheduledTime" not in ig and "useNextFreeSlot" not in ig  # POST_NOW means now
    assert ig["post"]["content"]["text"].endswith("#carart")
    assert len(li["post"]["content"]["text"].split("\n\n")[-1].split()) == 5  # LinkedIn hashtag cap

    assert x["post"]["accountId"] == "acc-x" and x["post"]["target"] == {"targetType": "twitter"}
    assert x["post"]["content"]["text"].startswith("Hook for twitter_thread")
    assert [t["text"] for t in x["post"]["content"]["additionalPosts"]] == [
        "Tweet 1 about lean crews.", "Tweet 2 about lean crews.", "Tweet 3 about lean crews."]

    reel = at.get(QUEUE, queue["instagram_reel"])["fields"]
    assert reel["Status"] == "Failed" and "Video URL" in reel["Error"]
    pub = at.get(QUEUE, queue["instagram_carousel"])["fields"]
    assert pub["Status"] == "Published" and pub["Post URL"] and pub["Published At"]
    assert at.get(QUEUE, queue["instagram_single"])["fields"]["Status"] == "Approved"  # still waiting

    # Studio adds the edited reel and re-approves it
    approve(at, queue["instagram_reel"], **{"Video URL": "https://cdn.x/reel.mp4"})
    publishing.publish(settings, at=at, blotato=bl)
    assert bl.posts[-1]["post"]["target"] == {"targetType": "instagram", "mediaType": "reel"}


def test_python_guard_catches_bad_formula(settings):
    """A wrongly built formula field that says POST_NOW for a future date must not post."""
    at, queue = queue_with_posts(settings)
    at.update(QUEUE, queue["linkedin_post"], {"Status": "Approved", "Post Date": FUTURE, "ready_to_post": "POST_NOW"})
    at.update(QUEUE, queue["instagram_single"], {"Status": "Ready for Review", "ready_to_post": "POST_NOW"})
    out = publishing.publish(settings, at=at, blotato=FakeBlotato())
    assert out["submitted"] == 0 and out["skipped"] == 2


def test_tweet_too_long_fails_cleanly(settings):
    fields = {"Format": "twitter_thread", "Caption": "Opener", "Thread": "ok\n\n---\n\n" + "x" * 300}
    with pytest.raises(ValueError, match="exceed 280"):
        publishing.build_body(fields, [], settings)


def test_tiktok_body(settings):
    body = publishing.build_body({"Format": "tiktok_video", "Caption": "Three people, one car ad.",
                                  "Hashtags": "#a #b #c #d #e #f #g"}, ["https://v.mp4"], settings)
    post = body["post"]
    assert post["accountId"] == "acc-tt" and post["content"]["platform"] == "tiktok"
    assert post["target"]["targetType"] == "tiktok" and post["target"]["privacyLevel"] == "PUBLIC_TO_EVERYONE"
    assert post["target"]["isYourBrand"] is True and post["target"]["isDraft"] is False
    assert post["content"]["text"].endswith("#a #b #c #d #e")  # TikTok hashtag cap
    with pytest.raises(ValueError, match="Video URL"):
        publishing.build_body({"Format": "tiktok_video", "Caption": "c"}, [], settings)


def test_shipped_config_is_instagram_and_tiktok():
    cfg = load_settings()
    assert set(cfg.section("generation")["formats"]) <= {k for k, v in generation.FORMATS.items()
                                                         if v["platform"] in ("instagram", "tiktok")}
    assert cfg.section("analytics")["platforms"] == ["instagram"]


def test_notion_is_optional(settings):
    with pytest.raises(pipeline.NothingToDo, match="Notion"):
        pipeline.run_blueprints(settings, claude=FakeClaude())


def test_kie_payload_for_budget_model(monkeypatch):
    from content_ideas import media
    kie = media.KieAI("key")
    sent = []
    monkeypatch.setattr(kie, "create_task", lambda model, inputs: sent.append((model, inputs)) or "t1")
    monkeypatch.setattr(kie, "task_status", lambda tid: ("success", ["https://img/1.png"], None))
    monkeypatch.setattr(media.time, "sleep", lambda s: None)
    jobs = kie.run([media.ImageJob("image", "x" * 1500, "4:5")], model="google/nano-banana", extra_input={},
                   resolution="", output_format="png", max_prompt_chars=1000)
    model, inputs = sent[0]
    assert model == "google/nano-banana" and "resolution" not in inputs and len(inputs["prompt"]) == 1000
    assert jobs[0].urls == ["https://img/1.png"]


def test_youtube_bodies(settings):
    for fmt in ("youtube_short", "youtube_long"):
        body = publishing.build_body({"Format": fmt, "Caption": "c", "Hashtags": "#a",
                                      "YouTube Title": "T" * 150}, ["https://v.mp4"], settings)
        t = body["post"]["target"]
        assert t["targetType"] == "youtube" and len(t["title"]) == 100 and t["privacyStatus"] == "public"
    with pytest.raises(ValueError, match="Video URL"):
        publishing.build_body({"Format": "youtube_long", "Caption": "c"}, [], settings)


def test_publish_single_record_requires_post_now(settings):
    at = FakeAirtable()
    rid = at.create(QUEUE, [{"Format": "linkedin_post", "Status": "Ready for Review"}])[0]["id"]
    with pytest.raises(ConfigError, match="not ready"):
        publishing.publish(settings, content_record_id=rid, at=at, blotato=FakeBlotato())


# ====================================================== Stage 6: analytics
def test_analytics_feedback_loop(settings):
    at = FakeAirtable()
    at.create(QUEUE, [
        {"Format": "instagram_carousel", "Topic": TOPIC, "Status": "Published",
         "Post URL": "https://www.instagram.com/p/MACHINE1/"},
        {"Format": "twitter_thread", "Topic": "gifting", "Status": "Published",
         "Post URL": "https://x.com/sixthgear/status/1800000000000000001"},
        {"Format": "linkedin_post", "Topic": "motorsport_heritage", "Status": "Published",
         "Caption": "We lost a £40k pitch last month. Here is what we changed.",
         "Post URL": "https://www.linkedin.com/feed/update/urn:li:share:7100000000000000001/"},
    ])
    ig_raw = [
        {"shortCode": "MACHINE1", "url": "https://www.instagram.com/p/MACHINE1/", "type": "Sidecar",
         "caption": "BTS", "likesCount": 900, "commentsCount": 80, "timestamp": "2026-12-10T10:00:00.000Z"},
        {"shortCode": "ORGANIC1", "url": "https://www.instagram.com/reel/ORGANIC1/", "type": "Video",
         "caption": "AI edit test", "likesCount": "1.2K", "commentsCount": 40, "videoPlayCount": 30000,
         "timestamp": "2026-12-09T10:00:00.000Z"},
        {"caption": "no shortcode"},
    ]
    x_raw = [{"id": "1800000000000000001", "url": "https://x.com/sixthgear/status/1800000000000000001",
              "text": "Hook", "likeCount": 40, "replyCount": 5, "retweetCount": 7, "quoteCount": 2,
              "viewCount": 5000, "createdAt": "Tue Dec 08 10:00:00 +0000 2026"},
             {"id": "1", "isRetweet": True}]
    li_raw = [{"linkedinUrl": "https://www.linkedin.com/posts/sixthgear_activity-7100000000000000999-abcd",
               "content": "We lost a £40k pitch last month. Here is what we changed. More text...",
               "engagement": {"likes": 120, "comments": 30, "shares": 9},
               "postedAt": {"date": "2026-12-07T10:00:00.000Z"}}]
    posts = [p for p in (analytics.normalise_instagram(r) for r in ig_raw) if p]
    posts += [p for p in (analytics.normalise_twitter(r) for r in x_raw) if p]
    posts += [p for p in (analytics.normalise_linkedin(r) for r in li_raw) if p]
    assert [p["format"] for p in posts] == ["instagram_carousel", "instagram_reel", "twitter_thread", "linkedin_post"]

    out = analytics.fetch_analytics(settings, FakeClaude(), at=at, posts=posts,
                                    store=storage.SQLiteStore(settings.sqlite_path))
    assert out["posts"] == 4 and out["matched"] == 3 and not out["warnings"]
    assert out["by_platform"] == {"instagram": 2, "twitter": 1, "linkedin": 1}
    rows = {r["fields"]["Post ID"]: r["fields"] for r in at.list("Analytics")}
    assert rows["MACHINE1"]["Source"] == "Content Machine" and rows["MACHINE1"]["Topic"] == TOPIC
    assert rows["ORGANIC1"]["Topic"] == "car_culture_and_scene" and rows["ORGANIC1"]["Views"] == 30000
    tweet = rows["1800000000000000001"]
    assert tweet["Platform"] == "X" and tweet["Reposts"] == 7 and tweet["Shares"] == 2
    assert tweet["Engagement"] == 40 + 5 + 2 + 7 and tweet["Topic"] == "gifting"
    li = rows["7100000000000000999"]  # matched by caption: share and activity ids differ
    assert li["Source"] == "Content Machine" and li["Reposts"] == 9 and li["Engagement"] == 159
    profile = feedback.load_profile(settings)
    assert set(profile["topics"]) == {TOPIC, "car_culture_and_scene", "gifting", "motorsport_heritage"}
    assert set(profile["platforms"]) == {"instagram", "twitter", "linkedin"}


def test_analytics_skips_unconfigured_platforms(settings, monkeypatch):
    settings.raw["analytics"]["platforms"] = ["instagram", "linkedin", "twitter"]
    monkeypatch.setenv("APIFY_API_TOKEN", "apify_test")
    monkeypatch.setenv("INSTAGRAM_USERNAME", "sixthgear")
    monkeypatch.setenv("LINKEDIN_PROFILE_URL", "")
    monkeypatch.setenv("TWITTER_USERNAME", "")
    calls = []
    monkeypatch.setattr(analytics, "run_actor", lambda token, actor, run_input: calls.append((actor, run_input)) or [])
    warnings = []
    assert analytics.scrape(settings, warnings) == []
    assert [c[0] for c in calls] == ["apify/instagram-scraper"]
    assert calls[0][1]["directUrls"] == ["https://www.instagram.com/sixthgear/"]
    assert len(warnings) == 2 and "TWITTER_USERNAME" in warnings[1]

    monkeypatch.setenv("INSTAGRAM_USERNAME", "")
    with pytest.raises(ConfigError, match="No social account"):
        analytics.scrape(settings, [])


def test_post_id_parsing():
    assert analytics.shortcode_of("https://www.instagram.com/reel/AbC_1-2/?igsh=x") == "AbC_1-2"
    assert analytics.shortcode_of("https://www.instagram.com/sixthgear/p/XyZ/") == "XyZ"
    assert analytics.shortcode_of(None) is None
    assert analytics.post_id_of("twitter", "https://twitter.com/a/status/123?s=20") == "123"
    assert analytics.post_id_of("linkedin", "https://www.linkedin.com/feed/update/urn:li:activity:7123456789012/") \
        == "7123456789012"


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


def test_blueprint_and_ingest_webhooks(settings, monkeypatch):
    from fastapi.testclient import TestClient

    from content_ideas import server

    monkeypatch.setenv("WEBHOOK_SECRET", "s3cret")
    seen = {}
    monkeypatch.setattr(pipeline, "run_blueprints",
                        lambda s, trend_record_id=None: seen.setdefault("bp", []).append(trend_record_id)
                        or {"blueprints": 1, "urls": ["https://notion.so/p"], "failed": []})
    monkeypatch.setattr(pipeline, "run_daily", lambda s, sources=None: seen.setdefault("daily", sources) and {"ok": 1})
    monkeypatch.setattr(pipeline, "run_create_posts", lambda s, trend_record_id=None, formats=None:
                        {"trends": 1, "posts": 2, "failed": [], "trend_ids": ["recT"]})
    monkeypatch.setattr(pipeline, "run_generate_media", lambda s, content_record_id=None:
                        (_ for _ in ()).throw(RuntimeError("kie down")))
    client = TestClient(server.create_app(settings))
    h = {"X-Webhook-Secret": "s3cret"}

    r = client.post("/webhooks/generate_notion_blueprint?wait=true", headers=h, json={"recordId": "recA"})
    assert r.status_code == 200 and r.json()["result"]["urls"] == ["https://notion.so/p"] and seen["bp"] == ["recA"]

    r = client.post("/webhooks/ingest_ideas?wait=true", headers=h)
    assert r.status_code == 200 and seen["daily"] == ["manual"]

    # create_post chains the blueprint and media; a failing follow-on stage doesn't fail the job
    r = client.post("/webhooks/create_post?wait=true", headers=h, json={"trend_record_id": "recT"})
    body = r.json()
    assert r.status_code == 200 and body["status"] == "succeeded"
    assert body["result"]["notion"] == [["https://notion.so/p"]] and "kie down" in body["result"]["media"]["error"]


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


def test_setup_airtable_adds_only_missing(settings):
    from content_ideas import airtable_setup

    class Resp:
        def __init__(self, data):
            self.status_code, self._data, self.text, self.content = 200, data, "", b"{}"

        def json(self):
            return self._data

    class Http:
        def __init__(self):
            self.posts = []

        def get(self, url, timeout=None):
            return Resp({"tables": [{"id": "tblQ", "name": "Content Queue",
                                     "fields": [{"name": "Name"}, {"name": "Caption"}, {"name": "ready_to_post"}]}]})

        def post(self, url, json=None, timeout=None):
            self.posts.append((url, json))
            return Resp({"id": "x"})

    class At:
        base_id, http = "appX", Http()

        def _throttle(self):
            pass

    at = At()
    out = airtable_setup.setup(settings, at=at)
    assert set(out["tables_created"]) == {"Ideas", "Ideas & Trends", "Analytics"}
    assert "Content Queue.Caption" not in out["fields_added"] and "Content Queue.Post Date" in out["fields_added"]
    assert "next_step" not in out  # formula already there
    table_posts = [b for u, b in at.http.posts if u.endswith("/tables")]
    ideas = next(b for b in table_posts if b["name"] == "Ideas")
    assert ideas["fields"][0] == {"name": "Idea", "type": "singleLineText"}  # primary field first
    queue_fields = [b for u, b in at.http.posts if "/tables/tblQ/fields" in u]
    post_date = next(f for f in queue_fields if f["name"] == "Post Date")
    assert post_date["type"] == "dateTime" and post_date["options"]["timeZone"] == "Europe/London"
    fmt = next(f for f in queue_fields if f["name"] == "Format")
    assert {"name": "tiktok_video"} in fmt["options"]["choices"]


def test_accounts_lists_enabled_platforms(settings, monkeypatch, capsys):
    from content_ideas import cli, publishing
    settings.raw["generation"]["formats"] = ["instagram_reel", "tiktok_video"]
    monkeypatch.setattr(cli, "load_settings", lambda _p=None: settings)

    class Bl:
        def accounts(self, platform):
            return [{"id": f"{platform}-1", "username": "sixthgear"}] if platform == "instagram" else []
    monkeypatch.setattr(publishing, "client", lambda s: Bl())
    assert cli.main(["accounts"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "BLOTATO_INSTAGRAM_ACCOUNT_ID = instagram-1" in out and "No tiktok account connected" in out


def test_raw_roundtrip(tmp_path):
    item = yt_items()[0]
    path = tmp_path / "raw.json"
    path.write_text(json.dumps([item.model_dump(mode="json")]))
    [back] = pipeline.load_raw(str(path))
    assert isinstance(back, ContentItem) and back.views == item.views and back.published_at == item.published_at


# ====================================================== product catalogue
SHOPIFY_PAGE = {"products": [
    {"handle": "porsche-911-lineage", "title": "Porsche 911 Lineage Print", "product_type": "Art Print",
     "tags": ["Porsche", "911", "Air-cooled", "Lineage"], "body_html": "<p>From the <b>original</b> to the 993.</p>",
     "variants": [{"price": "45.00"}, {"price": "30.00"}],
     "images": [{"src": "https://cdn.shopify.com/911-flat.jpg"}, {"src": "https://cdn.shopify.com/911-room.jpg"}]},
    {"handle": "le-mans-legends", "title": "Le Mans Legends", "product_type": "Art Print",
     "tags": "Motorsport, Le Mans", "body_html": "", "variants": [{"price": "35.00"}],
     "images": [{"src": "https://cdn.shopify.com/lemans.jpg"}]},
    {"handle": "no-photo", "title": "Gift card", "images": [], "variants": []},
]}


@pytest.fixture
def catalogue(settings, monkeypatch, tmp_path):
    """The store feed, served by a fake HTTP session; the cache goes to tmp_path."""
    requested = []

    class Resp:
        status_code, text = 200, ""
        content = b"{}"

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    class Http:
        def get(self, url, params=None, timeout=None):
            requested.append((url, params))
            return Resp(SHOPIFY_PAGE if params["page"] == 1 else {"products": []})

    settings.raw["products"]["enabled"] = True
    monkeypatch.setattr(products, "session", lambda: Http())
    monkeypatch.setattr(products, "cache_path", lambda s: tmp_path / "products.json")
    return requested


def test_product_feed_and_cache(settings, catalogue, monkeypatch):
    got = products.load(settings)
    assert catalogue == [("https://sixthgearstudios.co.uk/products.json", {"limit": 250, "page": 1})]
    assert [p.handle for p in got] == ["porsche-911-lineage", "le-mans-legends"]  # no-photo dropped
    p911 = got[0]
    assert p911.url == "https://sixthgearstudios.co.uk/products/porsche-911-lineage"
    assert p911.price == "30.00" and p911.summary == "From the original to the 993."
    assert got[1].tags == ["Motorsport", "Le Mans"]
    assert products.load(settings) == got and len(catalogue) == 1  # served from the cache
    # store unreachable + stale cache: the cached catalogue is still used
    settings.raw["products"]["cache_hours"] = 0
    monkeypatch.setattr(products, "fetch", lambda s: (_ for _ in ()).throw(RuntimeError("down")))
    assert [p.handle for p in products.load(settings)] == ["porsche-911-lineage", "le-mans-legends"]
    ranked = products.shortlist(got, "Le Mans 1970 Gulf 917 motorsport", 5)
    assert ranked[0].handle == "le-mans-legends"


def test_posts_feature_real_products(settings, catalogue):
    at = FakeAirtable()
    trend_id = at.create(TRENDS, [{"Title": "Every generation of the 911", "Status": "Approved", "Score": 9,
                                   "Platform": "Instagram", "Key Summary": "Porsche 911 lineage carousel",
                                   "Content Angle": "Lineage reveal"}])[0]["id"]
    fc = FakeClaude()
    formats = ["instagram_carousel", "instagram_single", "tiktok_slideshow"]
    generation.create_posts(settings, fc, at=at, trend_record_id=trend_id, formats=formats)
    assert fc.catalogue_handles[0] == "porsche-911-lineage"  # closest product listed first
    system = fc.calls[-1][2]
    assert "SixthGear Studios" in system and "video studio" not in system and "link in bio" in system

    queue = {r["fields"]["Format"]: r["fields"] for r in at.list(QUEUE)}
    carousel = queue["instagram_carousel"]
    assert carousel["Featured Products"] == "Porsche 911 Lineage Print\nLe Mans Legends"
    assert carousel["Product URLs"].splitlines()[0] == "https://sixthgearstudios.co.uk/products/porsche-911-lineage"
    slides = json.loads(carousel["Slides"])
    assert slides[0]["product_image_url"] == "https://cdn.shopify.com/911-flat.jpg"
    assert "product_image_url" not in slides[1]
    assert queue["instagram_single"]["Product Image URL"] == "https://cdn.shopify.com/911-flat.jpg"

    kie = FakeKie()
    out = generation.generate_media(settings, at=at, kie=kie)
    assert not out["failed"]
    after = {r["fields"]["Format"]: r["fields"] for r in at.list(QUEUE)}
    # slide 1 is the real product photo; only slides 2-3 went to Kie.ai
    assert after["instagram_carousel"]["Media URLs"].splitlines()[0] == "https://cdn.shopify.com/911-flat.jpg"
    assert after["instagram_carousel"]["AI Images"] == 2
    assert after["instagram_single"]["AI Images"] == 0  # the product photo, nothing rendered
    assert all(j.is_ai for jobs, _ in kie.calls for j in jobs)
    assert sum(len(jobs) for jobs, _ in kie.calls) == 4

    # TikTok slideshow: photo carousel with a title, music, and the AI label (it has AI slides)
    show = after["tiktok_slideshow"]
    body = publishing.build_body(show, show["Media URLs"].splitlines(), settings)["post"]
    assert len(body["content"]["mediaUrls"]) == 3
    assert body["target"]["title"] == "Hook for tiktok_slideshow"
    assert body["target"]["autoAddMusic"] is True and body["target"]["isAiGenerated"] is True
    single_body = publishing.build_body({**after["instagram_single"]}, ["https://x/1.jpg"], settings)["post"]
    assert single_body["target"]["targetType"] == "instagram"


def test_prompts_are_brand_driven(settings):
    from content_ideas import prompts
    brief = prompts.brand_brief(settings)
    assert "automotive art print" in brief and "Tom, 36" in brief
    assert "Free UK delivery" in brief and "never imply a car maker" in brief
    for text in (prompts.scoring_system(settings), prompts.synthesis_system(settings),
                 generation.copy_system(settings), blueprint.blueprint_system(settings)):
        assert "SixthGear Studios" in text
        assert "video studio" not in text and "video production studio" not in text
    # an older config with client_persona still works
    settings.raw["business"].pop("customer_persona")
    settings.raw["business"]["client_persona"] = "Sarah"
    assert "Target customer persona: Sarah" in prompts.brand_brief(settings)


# ====================================================== automatic videos
def test_reels_are_built_automatically(settings, catalogue, tmp_path, monkeypatch):
    """Real ffmpeg: product photo + AI scenes -> MP4 -> uploaded to Blotato -> Ready for Review."""
    pytest.importorskip("shutil").which("ffmpeg") or pytest.skip("ffmpeg not installed")
    import subprocess
    from content_ideas import video
    settings.raw["video"]["enabled"] = True
    imgs = {}
    for name, size in (("product", "600x900"), ("ai", "540x960")):
        imgs[name] = tmp_path / f"{name}.png"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}",
                        "-frames:v", "1", str(imgs[name])], check=True)
    music = tmp_path / "music"
    music.mkdir()
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=f=330:d=4",
                    str(music / "track.mp3")], check=True)
    settings.raw["video"]["music_dir"] = str(music)
    # product photos and Kie results are served from local files
    def download(url, dest):
        dest.write_bytes(imgs["product" if "shopify" in url else "ai"].read_bytes())
        return dest
    monkeypatch.setattr(video, "download", download)

    at = FakeAirtable()
    trend_id = at.create(TRENDS, [{"Title": "Every generation of the 911", "Status": "Approved", "Score": 9,
                                   "Key Summary": "Porsche 911 lineage", "Content Angle": "Lineage reveal"}])[0]["id"]
    fc = FakeClaude()
    generation.create_posts(settings, fc, at=at, trend_record_id=trend_id, formats=["instagram_reel", "tiktok_video"])
    assert "BUILDS these videos automatically" in fc.calls[-1][2]
    reel = next(r for r in at.list(QUEUE) if r["fields"]["Format"] == "instagram_reel")
    scenes = json.loads(reel["fields"]["Video Scenes"])
    assert scenes[0]["product_image_url"] == "https://cdn.shopify.com/911-flat.jpg"

    uploads = []

    class Bl(FakeBlotato):
        def upload_media(self, url):
            uploads.append(url)
            return f"https://database.blotato.com/v{len(uploads)}.mp4"

    kie = FakeKie()
    out = generation.generate_media(settings, at=at, kie=kie, blotato=Bl())
    assert out["videos"] == 2 and not out["failed"], at.list(QUEUE)
    assert not uploads  # videos go into Airtable, not straight to Blotato
    mp4s = [u for u in at.uploads if u[3] == "video/mp4"]
    assert len(mp4s) == 2 and all(len(u[4]) <= 4.8 * 1024 * 1024 for u in mp4s)
    mp4 = tmp_path / "check.mp4"
    mp4.write_bytes(mp4s[0][4])
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height",
                            "-of", "csv=p=0", str(mp4)], capture_output=True, text=True).stdout
    assert "video,1080,1920" in probe and "audio" in probe
    after = at.get(QUEUE, reel["id"])["fields"]
    assert after["Status"] == "Ready for Review" and after["Media"][0]["filename"].endswith(".mp4")
    assert after["AI Images"] == 2
    assert sum(len(jobs) for jobs, _ in kie.calls) == 4  # product scenes never go to Kie

    # publishing hands Blotato the Airtable copy of the video
    blot = Bl()
    approve(at, reel["id"])
    publishing.publish(settings, content_record_id=reel["id"], at=at, blotato=blot)
    assert uploads == [after["Media"][0]["url"]]
    assert blot.posts[0]["post"]["content"]["mediaUrls"] == ["https://database.blotato.com/v1.mp4"]


def test_scene_timing():
    from content_ideas import video
    assert video.scene_seconds([{"seconds": 3}] * 4, 12) == [3.0] * 4
    assert sum(video.scene_seconds([{"seconds": 10}] * 6, 20)) == pytest.approx(20, abs=0.1)
    assert video.wrap("every 911 generation, in order", 16) == ["EVERY 911", "GENERATION, IN", "ORDER"]


# ====================================================== manual posting (no Blotato, no AI images)
def test_manual_posting_pack(settings, catalogue, tmp_path, monkeypatch):
    """Free mode: product photos + brand text cards, videos stored in Airtable, paste-ready text."""
    import shutil
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    import subprocess
    from content_ideas import video
    settings.raw["media"]["ai_images"] = False
    settings.raw["publishing"]["mode"] = "manual"
    settings.raw["video"]["enabled"] = True
    settings.raw["video"]["music_dir"] = str(tmp_path / "no-music")
    photo = tmp_path / "product.png"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=600x900",
                    "-frames:v", "1", str(photo)], check=True)

    def download(url, dest):
        dest.write_bytes(photo.read_bytes())
        return dest
    monkeypatch.setattr(video, "download", download)

    at = FakeAirtable()
    trend_id = at.create(TRENDS, [{"Title": "Every generation of the 911", "Status": "Approved", "Score": 9,
                                   "Key Summary": "Porsche 911 lineage", "Content Angle": "Lineage reveal"}])[0]["id"]
    fc = FakeClaude()
    generation.create_posts(settings, fc, at=at, trend_record_id=trend_id,
                            formats=["instagram_carousel", "tiktok_slideshow", "tiktok_video"])
    assert "no AI images are made" in fc.calls[-1][2]
    queue = {r["fields"]["Format"]: r for r in at.list(QUEUE)}
    carousel = queue["instagram_carousel"]["fields"]
    assert carousel["Post Text"].startswith("Hook for instagram_carousel") and "#SixthGearStudios" in carousel["Post Text"]
    tiktok_tags = [w for w in queue["tiktok_video"]["fields"]["Post Text"].split() if w.startswith("#")]
    assert len(tiktok_tags) == 5  # fewer hashtags on TikTok

    kie = FakeKie()
    out = generation.generate_media(settings, at=at, kie=kie)  # no Blotato client: none is needed
    assert not out["failed"] and out["videos"] == 1
    assert kie.calls == []  # nothing paid for
    after = {r["fields"]["Format"]: r["fields"] for r in at.list(QUEUE)}
    c = after["instagram_carousel"]
    # slide 1 = the product photo (by URL); slides 2-3 = text cards uploaded to Airtable, kept in order by id
    assert c["Media"][0] == {"url": "https://cdn.shopify.com/911-flat.jpg"}
    assert [m.get("id") for m in c["Media"][1:]] == ["att1", "att2"]
    assert c["AI Images"] == 0 and c["Status"] == "Ready for Review"
    assert "Instagram → + → Post → select all 3" in c["How To Post"]
    assert "Published" in c["How To Post"] and "911-lineage" in c["How To Post"]
    card_uploads = [u for u in at.uploads if u[3] == "image/png"]
    assert card_uploads[0][4][:8] == b"\x89PNG\r\n\x1a\n"
    show = after["tiktok_slideshow"]
    assert "Title: Hook for tiktok_slideshow" in show["How To Post"] and "AI-generated" not in show["How To Post"]
    vid = after["tiktok_video"]
    mp4 = next(u for u in at.uploads if u[3] == "video/mp4")
    assert len(mp4[4]) < 4.8 * 1024 * 1024 and mp4[4][4:8] == b"ftyp"
    assert [m["id"] for m in vid["Media"]] == [f"att{at.uploads.index(mp4) + 1}"] and "Video URL" not in vid

    with pytest.raises(pipeline.NothingToDo, match="Manual posting"):
        publishing.publish(settings, at=at)


def test_analytics_spots_posts_you_made(settings):
    at = FakeAirtable()
    rid = at.create(QUEUE, [{"Format": "instagram_carousel", "Topic": TOPIC, "Status": "Ready for Review",
                             "Caption": "Every generation of the 911, in order. Which one is yours?"}])[0]["id"]
    raw = [{"shortCode": "MINE1", "url": "https://www.instagram.com/p/MINE1/", "type": "Sidecar",
            "caption": "Every generation of the 911, in order. Which one is yours?\n\n#porsche911",
            "likesCount": 500, "commentsCount": 20, "timestamp": "2026-12-12T10:00:00.000Z"}]
    posts = [analytics.normalise_instagram(r) for r in raw]
    out = analytics.fetch_analytics(settings, FakeClaude(), at=at, posts=posts,
                                    store=storage.SQLiteStore(settings.sqlite_path))
    assert out["matched"] == 1
    rec = at.get(QUEUE, rid)["fields"]
    assert rec["Status"] == "Published" and rec["Post URL"] == "https://www.instagram.com/p/MINE1/"


def test_brand_card_renders(settings, tmp_path):
    import shutil
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    from content_ideas import cards
    out = cards.render("Every 911 generation, in order", "From the original to the 993.",
                       tmp_path / "card.png", settings, "4:5")
    assert out.read_bytes()[:4] == b"\x89PNG"


def test_skipped_formats_are_asked_for_again(settings):
    class Lazy(FakeClaude):
        """Writes only the first requested post each time, like a model that stops early."""
        def __init__(self):
            super().__init__()
            self.copy_calls = 0

        def json_call(self, *, system, prompt, schema, **kw):
            data = super().json_call(system=system, prompt=prompt, schema=schema, **kw)
            if "angle" in schema["properties"]:
                self.copy_calls += 1
                data["posts"] = data["posts"][:1]
            return data

    formats = ["instagram_carousel", "instagram_single", "tiktok_slideshow"]
    claude = Lazy()
    package = generation.generate_package({"Title": "993 at 30"}, settings, claude, formats)
    assert [p["format"] for p in package["posts"]] == formats
    assert claude.copy_calls == 3


def test_queue_matching_skips_platforms_without_analytics():
    queue = [{"id": "recT", "fields": {"Format": "tiktok_video", "Caption": "x" * 40,
                                       "Post URL": "https://www.tiktok.com/@sixthgearstudios/video/7400000000000000001"}},
             {"id": "recS", "fields": {"Format": "tiktok_slideshow", "Caption": "y" * 40}}]
    posts = [{"platform": "instagram", "post_id": "abc", "caption": "z" * 40, "format": "instagram_single"}]
    analytics.match_queue(posts, queue)  # used to raise KeyError: 'tiktok'
    assert analytics.post_id_of("tiktok", queue[0]["fields"]["Post URL"]) == "7400000000000000001"
    assert "content_record_id" not in posts[0]



def test_auto_posting_spreads_the_day(settings):
    from datetime import datetime, timezone
    settings.raw["publishing"].update(auto_publish=True, schedule_ahead_hours=36,
                                      ready_formula="AND({Status}='Approved', {Post Date})",
                                      post_times={"instagram": ["12:30", "18:00"], "tiktok": ["17:00"]})
    morning = datetime(2026, 12, 14, 9, 23, tzinfo=timezone.utc)  # winter: London = UTC
    times = [generation.post_slot(settings, "instagram", n, morning).strftime("%d %H:%M") for n in range(3)]
    assert times == ["14 12:30", "14 18:00", "15 12:30"]
    assert generation.post_slot(settings, "tiktok", 0, morning).strftime("%d %H:%M") == "14 17:00"
    evening = datetime(2026, 12, 14, 21, 0, tzinfo=timezone.utc)
    assert generation.post_slot(settings, "tiktok", 0, evening).strftime("%d %H:%M") == "15 17:00"

    at = FakeAirtable()
    seeded_trend(at)
    generation.create_posts(settings, FakeClaude(), at=at, formats=["instagram_carousel", "instagram_single"])
    generation.generate_media(settings, at=at, kie=FakeKie())
    dates = sorted(r["fields"]["Post Date"] for r in at.list(QUEUE))
    assert all(r["fields"]["Status"] == "Approved" for r in at.list(QUEUE)) and dates[0] != dates[1]

    blot = FakeBlotato()
    out = publishing.publish(settings, at=at, blotato=blot)
    assert out["submitted"] == 2  # both handed over now, each with its own time
    assert sorted(p["scheduledTime"] for p in blot.posts) == [d.replace("+00:00", "Z") for d in dates]


def test_blotato_mode_without_a_key_stays_manual(settings, monkeypatch):
    monkeypatch.setenv("BLOTATO_API_KEY", "")
    settings.raw["publishing"].update(mode="blotato", auto_publish=True)
    assert settings.manual_posting
    assert generation.ready_fields(settings, "instagram") == {"Status": "Ready for Review"}
    with pytest.raises(pipeline.NothingToDo, match="Manual posting"):
        publishing.publish(settings, at=FakeAirtable())
