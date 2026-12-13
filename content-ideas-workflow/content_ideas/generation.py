"""Stage 3: content & asset generation.

create_posts():   Approved rows in "Ideas & Trends" -> Claude writes a content
                  package -> one "Content Queue" record per format (Status Draft).
generate_media(): Draft queue records -> Kie.ai renders single images and
                  carousel slides -> Status "Ready for Review". Text-only posts
                  (X threads) go straight to "Ready for Review"; Reels, Shorts and
                  long-form YouTube go to "Needs Video" (the studio films them).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from . import feedback, media
from .airtable import Airtable, formula_str
from .config import ConfigError, Settings
from .llm import Claude
from .prompts import brand_brief
from .scoring import topics

log = logging.getLogger(__name__)

# media: "slides" | "single" = Kie.ai renders it; "video" = studio films it; None = text only
FORMATS = {
    "instagram_carousel": {"platform": "instagram", "label": "Instagram Carousel", "media": "slides"},
    "instagram_single": {"platform": "instagram", "label": "Instagram Single Image", "media": "single"},
    "instagram_reel": {"platform": "instagram", "label": "Instagram Reel", "media": "video"},
    "linkedin_post": {"platform": "linkedin", "label": "LinkedIn Post", "media": "single"},
    "twitter_thread": {"platform": "twitter", "label": "X Thread", "media": None},
    "tiktok_video": {"platform": "tiktok", "label": "TikTok Video", "media": "video"},
    "youtube_short": {"platform": "youtube", "label": "YouTube Short", "media": "video"},
    "youtube_long": {"platform": "youtube", "label": "YouTube Long-form", "media": "video"},
}

# Content Queue statuses
DRAFT, READY, NEEDS_VIDEO, APPROVED, FAILED = "Draft", "Ready for Review", "Needs Video", "Approved", "Failed"

_S = {"type": "string"}


def package_schema(settings: Settings, formats: list[str]) -> dict[str, Any]:
    scene = {"type": "object", "additionalProperties": False,
             "required": ["timestamp", "visual", "voiceover", "on_screen_text"],
             "properties": {"timestamp": _S, "visual": _S, "voiceover": _S, "on_screen_text": _S}}
    slide = {"type": "object", "additionalProperties": False,
             "required": ["headline", "body", "image_prompt"],
             "properties": {"headline": _S, "body": _S, "image_prompt": _S}}
    post = {
        "type": "object", "additionalProperties": False,
        "required": ["format", "hook_structure", "hook", "caption", "thread", "hashtags", "call_to_action",
                     "slides", "image_prompt", "video_script"],
        "properties": {
            "format": {"type": "string", "enum": formats},
            "hook_structure": _S,
            "hook": _S,
            "thread": {"type": "array", "items": _S},
            "caption": _S,
            "hashtags": {"type": "array", "items": _S},
            "call_to_action": _S,
            "slides": {"type": "array", "items": slide},
            "image_prompt": _S,
            "video_script": {
                "type": "object", "additionalProperties": False,
                "required": ["title", "duration_seconds", "scenes", "video_prompt", "shot_list"],
                "properties": {"title": _S, "duration_seconds": {"type": "integer"},
                               "scenes": {"type": "array", "items": scene}, "video_prompt": _S,
                               "shot_list": {"type": "array", "items": _S}},
            },
        },
    }
    return {
        "type": "object", "additionalProperties": False,
        "required": ["topic", "angle", "posts"],
        "properties": {"topic": {"type": "string", "enum": topics(settings)}, "angle": _S,
                       "posts": {"type": "array", "items": post}},
    }


def copy_system(settings: Settings) -> str:
    gen = settings.section("generation")
    perf = feedback.prompt_block(feedback.load_profile(settings))
    return f"""You are the senior social copywriter and creative director for a UK video production studio.
You turn a trending topic into ready-to-publish posts that position the studio as the expert, show its craft,
and drive enquiries.

{brand_brief(settings)}
{perf}

Rules for every post:
- British English, brand tone. No clichés ("in today's fast-paced world", "game-changer", "let's dive in").
- hook_structure: name the viral hook structure you used, chosen from: {', '.join(gen.get('hook_structures', []))}. \
Vary structures across the posts.
- hook: the first line / first 2 seconds, written to that structure. Specific, curiosity- or tension-led, under \
15 words.
- caption: platform-native. It must open with the hook. Instagram: short paragraphs, line breaks, ends with the \
call to action. LinkedIn: 120-250 words, insight-led, a clear point of view from a studio that does this work daily, \
no emojis in the first line; structure it as hook line, a one-line "re-hook" that raises the stakes, short \
skimmable body (3-5 one-sentence paragraphs or a numbered breakdown), a takeaway, then a question that invites \
comments. YouTube: the video description (2-4 sentences). X thread: the caption is the first tweet. TikTok: 1-3 \
short lines, conversational, under 300 characters, ending with a question or the call to action.
- hashtags: {gen.get('hashtags_per_post', 8)} niche hashtags without spaces, mixing broad and specific. Do not repeat \
these, they are added automatically: {', '.join(gen.get('brand_hashtags', []))}.
- call_to_action: one line pointing to {settings.business.get('website')} or a DM, never pushy.
- Never invent statistics, client names or results. Reference the trend's source only if it is public news.

Format-specific fields (use empty values for fields that do not apply to a format):
- instagram_carousel: slides = {gen.get('carousel_slides', 7)} slides. Slide 1 is the hook, the last slide is the CTA. \
headline <= 8 words, body <= 25 words. image_prompt (under 60 words) describes a striking 4:5 visual for that slide (subject, setting, \
lighting, lens, composition) that leaves clean negative space for the headline. Keep a consistent look across slides.
- instagram_single and linkedin_post: image_prompt (under 60 words) = one premium, photographic 4:5 (Instagram) or 1.91:1-safe \
(LinkedIn) image concept. No text in the image unless essential.
- instagram_reel and youtube_short: video_script for a {gen.get('reel_seconds', 30)}-second vertical video the studio \
films itself: scenes with timestamps, what is on screen, voiceover and on-screen text; shot_list = the camera setups \
to film; video_prompt = a single text-to-video prompt for an AI b-roll generator to supplement the footage. \
title = the YouTube Shorts title (under 70 characters).
- tiktok_video: video_script for a {gen.get('reel_seconds', 30)}-second TikTok-native vertical video: a pattern-break \
hook in the first second, talking-to-camera or fast behind-the-scenes cuts, on-screen text on every beat, a payoff \
before the end. Same fields as instagram_reel; title empty. If the same idea also has an instagram_reel, make the \
script work for both (the studio films once and posts to both), but write a TikTok-specific caption.
- twitter_thread: thread = {gen.get('thread_tweets', 6)} tweets AFTER the first one (the caption). Each tweet under 270 \
characters, one idea per tweet, no hashtags except at most 2 in the last tweet, last tweet = CTA. No "1/" numbering.
- youtube_long: a {gen.get('long_form_minutes', 8)}-minute tutorial or breakdown. video_script.title = the YouTube \
title (under 70 characters, curiosity + keyword); scenes = the outline sections in order (timestamp like "00:00-00:45", \
visual = what is on screen / b-roll, voiceover = the talking points, on_screen_text = chapter title); start with a cold \
open hook and a promise, end with a CTA; shot_list = A-roll and B-roll setups; caption = the description.
Leave thread empty except for twitter_thread.
Write one post for each requested format, in the order requested."""


def copy_prompt(trend: dict[str, Any], formats: list[str], extra_context: str) -> str:
    return f"""Create one post for each of these formats: {', '.join(formats)}.

<trend>
Title: {trend.get('Title', '')}
Platform: {trend.get('Platform', '')}
Source: {trend.get('Source URL', '')}
Summary: {trend.get('Key Summary', '')}
Suggested angle: {trend.get('Content Angle', '')}
Topic: {trend.get('Topic', '')}
{extra_context}
</trend>

First choose the topic label and one-sentence angle for the studio, then write the posts."""


def generate_package(trend: dict[str, Any], settings: Settings, claude: Claude, formats: list[str],
                     extra_context: str = "") -> dict[str, Any]:
    data = claude.json_call(
        system=copy_system(settings),
        prompt=copy_prompt(trend, formats, extra_context),
        schema=package_schema(settings, formats),
        effort=settings.section("claude").get("copy_effort", "medium"),
    )
    got = [p["format"] for p in data.get("posts", [])]
    missing = set(formats) - set(got)
    if missing:
        log.warning("Copy package is missing formats: %s", ", ".join(sorted(missing)))
    return data


def merge_hashtags(generated: list[str], settings: Settings) -> list[str]:
    gen = settings.section("generation")
    tags: list[str] = []
    for tag in [*gen.get("brand_hashtags", []), *generated]:
        tag = "#" + tag.strip().lstrip("#").replace(" ", "")
        if len(tag) > 1 and tag.lower() not in {t.lower() for t in tags}:
            tags.append(tag)
    return tags[: int(gen.get("max_hashtags", 15))]


def format_script(script: dict[str, Any]) -> str:
    if not script or not script.get("scenes"):
        return ""
    lines = [f"{script.get('title', '')} ({script.get('duration_seconds', '?')}s)", ""]
    for s in script["scenes"]:
        lines.append(f"[{s['timestamp']}] VISUAL: {s['visual']}")
        if s.get("voiceover"):
            lines.append(f"    VO: {s['voiceover']}")
        if s.get("on_screen_text"):
            lines.append(f"    TEXT: {s['on_screen_text']}")
    if script.get("shot_list"):
        lines += ["", "SHOT LIST:"] + [f"- {s}" for s in script["shot_list"]]
    return "\n".join(lines)


def queue_fields(post: dict[str, Any], package: dict[str, Any], trend_rec: dict[str, Any],
                 settings: Settings) -> dict[str, Any]:
    fmt = post["format"]
    meta = FORMATS[fmt]
    script = post.get("video_script") or {}
    return {
        "Name": f"{meta['label']}: {post['hook'][:80]}",
        "Format": fmt,
        "Platform": meta["platform"],
        "Status": DRAFT,
        "Topic": package.get("topic"),
        "Angle": package.get("angle"),
        "Hook": post["hook"],
        "Hook Structure": post.get("hook_structure") or None,
        "Thread": "\n\n---\n\n".join(post.get("thread") or []) or None,
        "Caption": post["caption"],
        "Hashtags": " ".join(merge_hashtags(post.get("hashtags", []), settings)),
        "Call To Action": post.get("call_to_action"),
        "Slides": json.dumps(post.get("slides") or [], ensure_ascii=False, indent=1) if post.get("slides") else None,
        "Image Prompt": post.get("image_prompt") or None,
        "Video Script": format_script(script) or None,
        "Video Prompt": script.get("video_prompt") or None,
        "YouTube Title": script.get("title") if meta["platform"] == "youtube" else None,
        "Trend Title": trend_rec["fields"].get("Title"),
        "Trend Source URL": trend_rec["fields"].get("Source URL"),
        "Trend Record ID": trend_rec["id"],
    }


def preferred_formats(fields: dict[str, Any]) -> list[str]:
    """Map an idea's "Preferred Formats" (keys or labels) to format keys."""
    by_label = {v["label"].lower(): k for k, v in FORMATS.items()}
    out = []
    for value in fields.get("Preferred Formats") or []:
        key = value if value in FORMATS else by_label.get(str(value).lower())
        if key and key not in out:
            out.append(key)
    return out


def ready_fields(settings: Settings) -> dict[str, Any]:
    """Status for a post whose assets are done: human review, or straight to Approved."""
    if settings.section("publishing").get("auto_publish", False):
        return {"Status": APPROVED, "Post Date": datetime.now(timezone.utc).isoformat()}
    return {"Status": READY}


def create_posts(settings: Settings, claude: Claude, *, trend_record_id: str | None = None,
                 formats: list[str] | None = None, store=None, at: Airtable | None = None) -> dict[str, Any]:
    """Generate copy for one trend (by Airtable record id) or every Approved trend."""
    at = at or settings.airtable()
    trends_t, queue_t = settings.table("trends"), settings.table("content")
    default_formats = formats or settings.section("generation").get("formats", list(FORMATS))
    unknown = set(default_formats) - FORMATS.keys()
    if unknown:
        raise ConfigError(f"Unknown formats: {', '.join(sorted(unknown))}")

    if trend_record_id:
        trends = [at.get(trends_t, trend_record_id)]
    else:
        limit = int(settings.section("generation").get("max_trends_per_run", 5))
        trends = at.list(trends_t, formula="{Status}='Approved'", max_records=limit,
                         sort=[("Score", "desc")])
    summary: dict[str, Any] = {"trends": 0, "posts": 0, "failed": [], "trend_ids": []}
    for rec in trends:
        rid = rec["id"]
        at.update(trends_t, rid, {"Status": "Generating"})  # claim it so a parallel run skips it
        try:
            context = []
            if store is not None:
                item = store.get_item(rec["fields"].get("Source URL", ""))
                if item and item.description and item.platform != "Manual":
                    context.append(f"Source description: {item.description[:1200]}")
            if rec["fields"].get("Description"):
                context.append(f"Team brief: {rec['fields']['Description'][:1500]}")
            extra = "\n".join(context)
            # A team idea's Preferred Formats win, unless formats were passed explicitly.
            chosen = formats or preferred_formats(rec["fields"]) or default_formats
            package = generate_package(rec["fields"], settings, claude, chosen, extra)
            fields = [queue_fields(p, package, rec, settings) for p in package.get("posts", [])
                      if p.get("format") in FORMATS]
            at.create(queue_t, fields)
            at.update(trends_t, rid, {"Status": "Generated", "Topic": package.get("topic")})
            summary["trends"] += 1
            summary["posts"] += len(fields)
            summary["trend_ids"].append(rid)
            log.info("Generated %d posts for trend %s", len(fields), rid)
        except Exception as exc:
            log.exception("Copy generation failed for trend %s", rid)
            at.update(trends_t, rid, {"Status": "Error", "Error": str(exc)[:1000]})
            summary["failed"].append(rid)
    return summary


def _image_jobs(fields: dict[str, Any], settings: Settings) -> list[media.ImageJob]:
    cfg = settings.section("media")
    kind = FORMATS[fields["Format"]]["media"]
    if kind == "slides":
        slides = json.loads(fields.get("Slides") or "[]")
        jobs = []
        for n, s in enumerate(slides, 1):
            prompt = s["image_prompt"]
            if cfg.get("render_text_on_slides", True) and s.get("headline"):
                prompt += (f"\nTypography: bold, clean sans-serif headline text reading exactly \"{s['headline']}\" "
                           "placed in the negative space, high contrast, perfectly legible, no other text.")
            jobs.append(media.ImageJob(f"slide-{n}", media.styled(prompt, settings),
                                       cfg.get("carousel_aspect_ratio", "4:5")))
        return jobs
    if kind == "single" and fields.get("Image Prompt"):
        ratio = cfg.get("linkedin_aspect_ratio", "16:9") if fields["Format"] == "linkedin_post" \
            else cfg.get("single_aspect_ratio", "4:5")
        return [media.ImageJob("image", media.styled(fields["Image Prompt"], settings), ratio)]
    return []


def generate_media(settings: Settings, *, content_record_id: str | None = None,
                   at: Airtable | None = None, kie: media.KieAI | None = None) -> dict[str, Any]:
    """Render images for Draft queue records (or one record)."""
    at = at or settings.airtable()
    queue_t = settings.table("content")
    cfg = settings.section("media")
    if content_record_id:
        records = [at.get(queue_t, content_record_id)]
    else:
        records = at.list(queue_t, formula=f"{{Status}}={formula_str(DRAFT)}",
                          max_records=int(cfg.get("max_records_per_run", 10)))
    summary = {"records": 0, "images": 0, "failed": []}
    for rec in records:
        rid, fields = rec["id"], rec["fields"]
        kind = FORMATS.get(fields.get("Format"), {}).get("media")
        if kind == "video":  # Reels, Shorts, long-form: the studio films and edits these
            at.update(queue_t, rid, {"Status": NEEDS_VIDEO})
            summary["records"] += 1
            continue
        if kind is None:  # text-only (X threads)
            at.update(queue_t, rid, ready_fields(settings))
            summary["records"] += 1
            continue
        jobs = _image_jobs(fields, settings)
        if not jobs:
            at.update(queue_t, rid, {"Status": FAILED, "Error": "No image prompt to render"})
            summary["failed"].append(rid)
            continue
        at.update(queue_t, rid, {"Status": "Rendering"})
        kie = kie or media.client(settings)
        kie.run(jobs, model=cfg.get("model", "nano-banana-pro"), extra_input=cfg.get("extra_input", {}),
                resolution=cfg.get("resolution", "2K"), output_format=cfg.get("output_format", "png"),
                poll_interval=float(cfg.get("poll_interval_seconds", 6)),
                timeout=float(cfg.get("timeout_seconds", 600)),
                max_prompt_chars=int(cfg.get("max_prompt_chars", 0)))
        errors = [f"{j.key}: {j.error}" for j in jobs if j.error]
        urls = [j.urls[0] for j in jobs if j.urls]
        if errors:
            at.update(queue_t, rid, {"Status": FAILED, "Error": "; ".join(errors)[:1000],
                                     "Media URLs": "\n".join(urls) or None})
            summary["failed"].append(rid)
            continue
        at.update(queue_t, rid, {
            **ready_fields(settings),
            "Media URLs": "\n".join(urls),
            "Media": [{"url": u} for u in urls],  # Airtable copies them, so links outlive Kie's expiry
            "Image Prompts Used": "\n\n".join(f"[{j.key}] {j.prompt}" for j in jobs),
            "Error": "",
        })
        summary["records"] += 1
        summary["images"] += len(urls)
    return summary
