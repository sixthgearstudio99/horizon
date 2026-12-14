"""Stage 3: content & asset generation.

create_posts():   Approved rows in "Ideas & Trends" -> Claude writes a content
                  package -> one "Content Queue" record per format (Status Draft).
generate_media(): Draft queue records -> single images and carousel / slideshow
                  slides: real product photos from the store where Claude chose a
                  product, Kie.ai renders the rest -> Status "Ready for Review".
                  Reels, TikTok videos and Shorts are built automatically from
                  per-scene stills (video.py, ffmpeg) -> "Ready for Review".
                  Text-only posts (X threads) go straight to "Ready for Review";
                  long-form YouTube (or any video when [video] is off) goes to
                  "Needs Video" (you film it).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import feedback, media, products, video
from .airtable import Airtable, formula_str
from .config import ConfigError, Settings
from .llm import Claude
from .prompts import a_kind, brand_brief, business_goal
from .scoring import topics

log = logging.getLogger(__name__)

# media: "slides" | "single" = images (product photos or Kie.ai); "video" = built from stills
# (video.py) or filmed by you; None = text only
FORMATS = {
    "instagram_carousel": {"platform": "instagram", "label": "Instagram Carousel", "media": "slides"},
    "instagram_single": {"platform": "instagram", "label": "Instagram Single Image", "media": "single"},
    "instagram_reel": {"platform": "instagram", "label": "Instagram Reel", "media": "video"},
    "linkedin_post": {"platform": "linkedin", "label": "LinkedIn Post", "media": "single"},
    "twitter_thread": {"platform": "twitter", "label": "X Thread", "media": None},
    "tiktok_slideshow": {"platform": "tiktok", "label": "TikTok Photo Slideshow", "media": "slides"},
    "tiktok_video": {"platform": "tiktok", "label": "TikTok Video", "media": "video"},
    "youtube_short": {"platform": "youtube", "label": "YouTube Short", "media": "video"},
    "youtube_long": {"platform": "youtube", "label": "YouTube Long-form", "media": "video"},
}

# Content Queue statuses
DRAFT, READY, NEEDS_VIDEO, APPROVED, FAILED = "Draft", "Ready for Review", "Needs Video", "Approved", "Failed"

_S = {"type": "string"}


def _handle_enum(handles: list[str], blank: bool) -> dict[str, Any]:
    return {"type": "string", "enum": ([""] if blank else []) + list(handles) or [""]}


def package_schema(settings: Settings, formats: list[str], handles: list[str] | None = None) -> dict[str, Any]:
    """handles: the catalogue products Claude may feature (constrained so it can't invent one)."""
    handles = handles or []
    scene = {"type": "object", "additionalProperties": False,
             "required": ["timestamp", "seconds", "visual", "voiceover", "on_screen_text", "product_handle",
                          "image_prompt"],
             "properties": {"timestamp": _S, "seconds": {"type": "integer"}, "visual": _S, "voiceover": _S,
                            "on_screen_text": _S, "product_handle": _handle_enum(handles, True),
                            "image_prompt": _S}}
    slide = {"type": "object", "additionalProperties": False,
             "required": ["headline", "body", "product_handle", "image_prompt"],
             "properties": {"headline": _S, "body": _S, "product_handle": _handle_enum(handles, True),
                            "image_prompt": _S}}
    post = {
        "type": "object", "additionalProperties": False,
        "required": ["format", "hook_structure", "hook", "caption", "thread", "hashtags", "call_to_action",
                     "product_handles", "slides", "image_product_handle", "image_prompt", "video_script"],
        "properties": {
            "format": {"type": "string", "enum": formats},
            "hook_structure": _S,
            "hook": _S,
            "thread": {"type": "array", "items": _S},
            "caption": _S,
            "hashtags": {"type": "array", "items": _S},
            "call_to_action": _S,
            "product_handles": {"type": "array", "items": _handle_enum(handles, not handles)},
            "slides": {"type": "array", "items": slide},
            "image_product_handle": _handle_enum(handles, True),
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
    name = settings.business.get("name", "the brand")
    return f"""You are the senior social copywriter and creative director for {name}, {a_kind(settings)}.
You turn a trending topic or a team idea into ready-to-publish posts that the brand's audience wants to save, \
share and comment on, and that lead naturally to its products. Goal: {business_goal(settings)}

{brand_brief(settings)}
{perf}

Rules for every post:
- British English, brand tone. No clichés ("in today's fast-paced world", "game-changer", "let's dive in", \
"petrolheads assemble"). Enthusiast to enthusiast: the facts and details must be right.
- hook_structure: name the viral hook structure you used, chosen from: {', '.join(gen.get('hook_structures', []))}. \
Vary structures across the posts.
- hook: the first line / first slide / first 2 seconds, written to that structure. Specific, curiosity-, \
nostalgia- or tension-led, under 15 words.
- caption: platform-native. It must open with the hook. Instagram: short paragraphs, line breaks, a line of \
story or detail a fan would appreciate, ends with the call to action. TikTok: 1-3 short lines, conversational, \
under 300 characters, ending with a question or the call to action. LinkedIn: 120-250 words, insight-led. \
YouTube: the video description (2-4 sentences). X thread: the caption is the first tweet.
- hashtags: {gen.get('hashtags_per_post', 8)} niche hashtags without spaces, mixing broad car-culture tags and \
specific ones (model, generation, race, era). Do not repeat these, they are added automatically: \
{', '.join(gen.get('brand_hashtags', []))}.
- product_handles: the 0-3 products from <catalogue> this post features or links to, best match first. Only \
feature a product that genuinely fits the post (the same car, era, race or theme); an empty list is fine for a \
pure story post. Never claim the store sells something that is not in the catalogue.
- call_to_action: one line. Instagram and TikTok captions can't hold links, so point to "the link in bio" and \
name the featured print or collection (or the newsletter offer). Never pushy, and only offers from the brief.
- Never invent statistics, prices, reviews or customer stories. Reference the source only if it is public news.

{image_rules(settings)}

Format-specific fields (use empty values for fields that do not apply to a format):
- instagram_carousel: slides = {gen.get('carousel_slides', 6)} slides (4:5). Slide 1 is the hook, the last slide \
is the CTA (usually the featured print). headline <= 8 words, body <= 25 words.
- tiktok_slideshow: slides = {gen.get('slideshow_slides', 5)} vertical 9:16 photos for a TikTok photo \
slideshow: slide 1 = the hook as a bold headline, then one beat per slide (e.g. one generation or one moment per \
slide), last slide = the print or the CTA. headline <= 6 words, body <= 15 words (shown as on-screen text).
- instagram_single and linkedin_post: one image: image_product_handle or image_prompt (4:5 for Instagram, \
1.91:1-safe for LinkedIn). No text in an AI image unless essential.
{video_rules(settings)}
- twitter_thread: thread = {gen.get('thread_tweets', 6)} tweets AFTER the first one (the caption). Each tweet under \
270 characters, one idea per tweet, no hashtags except at most 2 in the last tweet, last tweet = CTA.
- youtube_long: a {gen.get('long_form_minutes', 8)}-minute story or breakdown. video_script.title = the YouTube \
title (under 70 characters); scenes = the outline sections in order (timestamp like "00:00-00:45", visual, \
voiceover, on_screen_text = chapter title); shot_list = A-roll and B-roll; caption = the description.
Leave thread empty except for twitter_thread.
Write one post for each requested format, in the order requested."""


def ai_images(settings: Settings) -> bool:
    """[media] ai_images: Kie.ai images (about 2p each) for anything without a product photo;
    false = free brand text cards instead."""
    return bool(settings.section("media").get("ai_images", False))


def image_rules(settings: Settings) -> str:
    if ai_images(settings):
        return """Images. Carousel slides, slideshow slides and single images are either a real product photo or an AI image:
- product_handle / image_product_handle = a handle from <catalogue> to use that product's real photo (best for \
the reveal, "the print", room and gift slides; at least one slide of every carousel and slideshow should show a \
featured product when there is one). Leave it "" for an AI image and write image_prompt.
- image_prompt (under 60 words, when the image is AI): a striking visual in the brand style (subject, setting, \
light, composition) that leaves clean negative space for a headline. Cars must be described accurately by make, \
model and generation, with no logos, badges or liveries. Keep one consistent look across slides. When a product \
photo is used, image_prompt may be ""."""
    return """Images. Carousel slides, slideshow slides, single images and video scenes are either a real product \
photo or a clean brand text card (bold uppercase headline on off-white, a red rule, the body line underneath):
- product_handle / image_product_handle = a handle from <catalogue> to show that product's real photo. Use \
product photos generously: every carousel and slideshow should show the featured print on at least 2 slides \
(a product used twice shows a different photo of it), and a single image should usually be a product photo.
- Every other slide is a text card, so its headline and body must work on their own as bold typography \
(a hook, a fact, a question, a list item). image_prompt = "" everywhere: no AI images are made."""


def video_rules(settings: Settings) -> str:
    gen = settings.section("generation")
    secs = gen.get("reel_seconds", 30)
    if video.enabled(settings):
        return f"""- instagram_reel, tiktok_video and youtube_short: the machine BUILDS these videos automatically, so \
write the video_script as {gen.get('reel_scenes', 7)} scenes for a ~{secs}-second vertical (9:16) video. Each scene \
is ONE still image shown with a slow push-in and its on-screen text, crossfading to the next, set to music. \
There is no voiceover, so on_screen_text carries the whole story: <= 7 words per scene, punchy, scene 1 is a \
pattern-break hook, the last scene is the payoff + CTA (the featured print). Per scene: seconds (2-5; the hook \
2-3), the image = product_handle (a real product photo from <catalogue>: use it for the print reveal and CTA \
scenes) or "" with {"image_prompt (an AI image, under 60 words, vertical composition, no text in the image, leave the top third calm for the on-screen text)" if ai_images(settings) else 'image_prompt "" (the scene becomes a bold text card of its on_screen_text, so alternate product photos and text cards)'}; \
visual = a short description of the image; voiceover = "". \
timestamp like "0-3s". shot_list = [] and video_prompt = "". title = the YouTube Shorts title (under 70 \
characters), empty for Reels and TikTok. If an idea has both an instagram_reel and a tiktok_video, vary the \
hook and order so they are not identical, and write platform-specific captions."""
    return f"""- instagram_reel and youtube_short: video_script for a {secs}-second vertical video you can film on a \
phone (e.g. unboxing a print, hanging it, a room reveal, the print next to the real car): scenes with timestamps \
and seconds, what is on screen, voiceover and on-screen text (product_handle "" and image_prompt ""); \
shot_list = the shots to film; video_prompt = a single text-to-video prompt for optional AI b-roll. \
title = the YouTube Shorts title (under 70 characters).
- tiktok_video: as instagram_reel but TikTok-native: a pattern-break hook in the first second, fast cuts, \
on-screen text on every beat; title empty. If the idea also has an instagram_reel, make the script work for \
both (film once, post to both), but write a TikTok-specific caption."""


def catalogue_block(items: list[products.Product]) -> str:
    if not items:
        return "<catalogue>\n(no product catalogue available: leave every product field empty)\n</catalogue>"
    lines = "\n".join(p.prompt_line() for p in items)
    return ("<catalogue>\nProducts in the store (handle | title | type | price | tags | description), closest to "
            f"this idea first:\n{lines}\n</catalogue>")


def copy_prompt(trend: dict[str, Any], formats: list[str], extra_context: str,
                catalogue: list[products.Product] | None = None) -> str:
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

{catalogue_block(catalogue or [])}

First choose the topic label and a one-sentence angle for the brand, then write the posts."""


def generate_package(trend: dict[str, Any], settings: Settings, claude: Claude, formats: list[str],
                     extra_context: str = "", catalogue: list[products.Product] | None = None) -> dict[str, Any]:
    handles = [p.handle for p in catalogue or []]
    effort = settings.section("claude").get("copy_effort", "medium")
    data = claude.json_call(
        system=copy_system(settings),
        prompt=copy_prompt(trend, formats, extra_context, catalogue),
        schema=package_schema(settings, formats, handles),
        effort=effort,
    )
    data["posts"] = [p for p in data.get("posts") or [] if p.get("format") in formats]
    # Claude sometimes stops after one or two posts: ask again for just the formats it skipped.
    for _ in range(int(settings.section("generation").get("missing_format_retries", 2))):
        missing = [f for f in formats if f not in {p["format"] for p in data["posts"]}]
        if not missing:
            break
        log.info("Asking again for missing formats: %s", ", ".join(missing))
        more = claude.json_call(
            system=copy_system(settings),
            prompt=copy_prompt(trend, missing, extra_context, catalogue)
            + f"\n\nYou already chose topic \"{data.get('topic')}\" and angle \"{data.get('angle')}\": keep them, "
              f"and write one post for each of the {len(missing)} formats listed, no more and no fewer.",
            schema=package_schema(settings, missing, handles),
            effort=effort,
        )
        data["posts"] += [p for p in more.get("posts") or [] if p.get("format") in missing]
    missing = set(formats) - {p["format"] for p in data["posts"]}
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
        image = (f"product photo ({s['product_handle']})" if s.get("product_handle")
                 else f"AI image: {s['image_prompt']}" if s.get("image_prompt") else "")
        lines.append(f"[{s['timestamp']}] VISUAL: {s['visual']}" + (f"  [{image}]" if image else ""))
        if s.get("voiceover"):
            lines.append(f"    VO: {s['voiceover']}")
        if s.get("on_screen_text"):
            lines.append(f"    TEXT: {s['on_screen_text']}")
    if script.get("shot_list"):
        lines += ["", "SHOT LIST:"] + [f"- {s}" for s in script["shot_list"]]
    return "\n".join(lines)


def resolve_products(post: dict[str, Any], catalogue: dict[str, products.Product]) -> dict[str, Any]:
    """Featured products, and the real photo for each slide / single image that uses one.

    A product used on several slides shows a different photo of it each time, where it has them.
    Unknown handles are ignored (the slide or image falls back to its AI prompt).
    """
    featured: list[products.Product] = []
    scenes_in = (post.get("video_script") or {}).get("scenes") or []
    for handle in [*(post.get("product_handles") or []), post.get("image_product_handle") or "",
                   *[sl.get("product_handle") or "" for sl in post.get("slides") or []],
                   *[sc.get("product_handle") or "" for sc in scenes_in]]:
        if handle in catalogue and catalogue[handle] not in featured:
            featured.append(catalogue[handle])
    used: dict[str, int] = {}

    def photo(handle: str) -> str | None:
        product = catalogue.get(handle or "")
        if not product or not product.images:
            return None
        n = used.get(handle, 0)
        used[handle] = n + 1
        return product.images[n % len(product.images)]

    slides = []
    for sl in post.get("slides") or []:
        sl = dict(sl)
        url = photo(sl.get("product_handle", ""))
        if url:
            sl["product_image_url"] = url
        else:
            sl.pop("product_handle", None)
        slides.append(sl)
    scenes = []
    for sc in scenes_in:
        sc = dict(sc)
        url = photo(sc.get("product_handle", ""))
        if url:
            sc["product_image_url"] = url
        else:
            sc.pop("product_handle", None)
        scenes.append(sc)
    return {"featured": featured, "slides": slides, "scenes": scenes,
            "single_image": photo(post.get("image_product_handle", ""))}


def queue_fields(post: dict[str, Any], package: dict[str, Any], trend_rec: dict[str, Any],
                 settings: Settings, catalogue: dict[str, products.Product] | None = None) -> dict[str, Any]:
    fmt = post["format"]
    meta = FORMATS[fmt]
    script = post.get("video_script") or {}
    prod = resolve_products(post, catalogue or {})
    slides = prod["slides"]
    fields = {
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
        "Slides": json.dumps(slides, ensure_ascii=False, indent=1) if slides else None,
        "Image Prompt": post.get("image_prompt") or None,
        "Product Image URL": prod["single_image"] if meta["media"] == "single" else None,
        "Video Scenes": json.dumps(prod["scenes"], ensure_ascii=False, indent=1)
        if meta["media"] == "video" and prod["scenes"] else None,
        "Featured Products": "\n".join(p.title for p in prod["featured"]) or None,
        "Product URLs": "\n".join(p.url for p in prod["featured"]) or None,
        "Video Script": format_script(script) or None,
        "Video Prompt": script.get("video_prompt") or None,
        "YouTube Title": script.get("title") if meta["platform"] == "youtube" else None,
        "Trend Title": trend_rec["fields"].get("Title"),
        "Trend Source URL": trend_rec["fields"].get("Source URL"),
        "Trend Record ID": trend_rec["id"],
    }
    from .publishing import post_text  # publishing imports this module
    fields["Post Text"] = post_text(fields, meta["platform"]) if meta["platform"] != "twitter" else None
    return fields


def preferred_formats(fields: dict[str, Any]) -> list[str]:
    """Map an idea's "Preferred Formats" (keys or labels) to format keys."""
    by_label = {v["label"].lower(): k for k, v in FORMATS.items()}
    out = []
    for value in fields.get("Preferred Formats") or []:
        key = value if value in FORMATS else by_label.get(str(value).lower())
        if key and key not in out:
            out.append(key)
    return out


def post_slot(settings: Settings, platform: str | None, n: int, now: datetime | None = None) -> datetime:
    """The n-th posting time for a platform, from [publishing] post_times (UK times).

    Slots already past today move to tomorrow; more posts than slots spill onto the next days."""
    from zoneinfo import ZoneInfo
    cfg = settings.section("publishing")
    zone = ZoneInfo(cfg.get("timezone", "Europe/London"))
    times = (cfg.get("post_times") or {}).get(platform or "") or []
    now = now or datetime.now(timezone.utc)
    if not times:
        return now
    local_now = now.astimezone(zone)
    hour, minute = (int(x) for x in times[n % len(times)].split(":"))
    when = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=n // len(times))
    if when <= local_now:
        when += timedelta(days=1)
    return when.astimezone(timezone.utc)


def ready_fields(settings: Settings, platform: str | None = None, n: int = 0) -> dict[str, Any]:
    """Status for a post whose assets are done: human review, or straight to Approved with a posting time."""
    if settings.section("publishing").get("auto_publish", False) and not settings.manual_posting:
        return {"Status": APPROVED, "Post Date": post_slot(settings, platform, n).isoformat()}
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
    catalogue = products.load(settings) if trends else []
    by_handle = products.by_handle(catalogue)
    shortlist_size = int(settings.section("products").get("max_in_prompt", 40))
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
            f = rec["fields"]
            idea_text = " ".join(str(f.get(k) or "") for k in ("Title", "Key Summary", "Content Angle", "Topic",
                                                                "Description")) + " " + extra
            shortlist = products.shortlist(catalogue, idea_text, shortlist_size)
            package = generate_package(f, settings, claude, chosen, extra, shortlist)
            fields = [queue_fields(p, package, rec, settings, by_handle) for p in package.get("posts", [])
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


def _card(key: str, headline: str, body: str, ratio: str) -> media.ImageJob:
    return media.ImageJob(key, f"text card: {headline}", ratio, card={"headline": headline, "body": body})


def _image_jobs(fields: dict[str, Any], settings: Settings) -> list[media.ImageJob]:
    cfg = settings.section("media")
    fmt = fields["Format"]
    kind = FORMATS[fmt]["media"]
    use_ai = ai_images(settings)
    if kind == "slides":
        ratio = cfg.get("slideshow_aspect_ratio", "9:16") if fmt == "tiktok_slideshow" \
            else cfg.get("carousel_aspect_ratio", "4:5")
        slides = json.loads(fields.get("Slides") or "[]")
        jobs = []
        for n, s in enumerate(slides, 1):
            if s.get("product_image_url"):  # the real product photo, used as-is
                jobs.append(media.ImageJob(f"slide-{n}", f"product photo: {s.get('product_handle', '')}", ratio,
                                           direct_url=s["product_image_url"]))
                continue
            if not use_ai:
                jobs.append(_card(f"slide-{n}", s.get("headline", ""), s.get("body", ""), ratio))
                continue
            prompt = s.get("image_prompt") or ""
            if not prompt.strip():
                prompt = f"An editorial graphic slide for: {s.get('headline', '')}"
            if cfg.get("render_text_on_slides", True) and s.get("headline"):
                prompt += (f"\nTypography: bold, condensed, uppercase sans-serif headline reading exactly "
                           f"\"{s['headline']}\" placed in the negative space, high contrast, perfectly legible, "
                           "no other text.")
            jobs.append(media.ImageJob(f"slide-{n}", media.styled(prompt, settings), ratio))
        return jobs
    if kind == "single":
        ratio = cfg.get("linkedin_aspect_ratio", "16:9") if fmt == "linkedin_post" \
            else cfg.get("single_aspect_ratio", "4:5")
        if fields.get("Product Image URL"):
            return [media.ImageJob("image", "product photo", ratio, direct_url=fields["Product Image URL"])]
        if use_ai and fields.get("Image Prompt"):
            return [media.ImageJob("image", media.styled(fields["Image Prompt"], settings), ratio)]
        if not use_ai and fields.get("Hook"):
            return [_card("image", fields["Hook"], "", ratio)]
    return []


class _Clients:
    """Kie.ai, Blotato and Airtable clients, created only when a record needs them."""

    def __init__(self, settings: Settings, kie=None, blotato=None, at=None):
        self.settings, self._kie, self._blotato, self.at = settings, kie, blotato, at

    @property
    def kie(self):
        self._kie = self._kie or media.client(self.settings)
        return self._kie

    @property
    def blotato(self):
        if self._blotato is None:
            from .publishing import client  # publishing imports this module
            self._blotato = client(self.settings)
        return self._blotato


def _render(jobs: list[media.ImageJob], settings: Settings, clients: _Clients) -> list[media.ImageJob]:
    """Product photos are used as-is; AI jobs go to Kie.ai (cards are made separately). Returns the AI jobs."""
    cfg = settings.section("media")
    ai_jobs = [j for j in jobs if j.is_ai]
    for j in jobs:
        if j.direct_url:
            j.urls = [j.direct_url]
    if ai_jobs:
        clients.kie.run(ai_jobs, model=cfg.get("model", "nano-banana-pro"), extra_input=cfg.get("extra_input", {}),
                        resolution=cfg.get("resolution", "2K"), output_format=cfg.get("output_format", "png"),
                        poll_interval=float(cfg.get("poll_interval_seconds", 6)),
                        timeout=float(cfg.get("timeout_seconds", 600)),
                        max_prompt_chars=int(cfg.get("max_prompt_chars", 0)))
    return ai_jobs


def _make_card(job: media.ImageJob, out: Path, settings: Settings) -> Path:
    from . import cards
    return cards.render(job.card["headline"], job.card.get("body", ""), out, settings, job.aspect_ratio)


def _upload(rid: str, path: Path, content_type: str, clients: _Clients) -> dict[str, Any]:
    """A file made here (card, video) goes straight into the record's Media field in Airtable."""
    return clients.at.upload_attachment(rid, "Media", path.read_bytes(), path.name, content_type)


def _host_cards(rid: str, jobs: list[media.ImageJob], settings: Settings, clients: _Clients) -> None:
    cards_ = [j for j in jobs if j.card]
    if not cards_:
        return
    with video.tempdir() as tmp:
        for j in cards_:
            path = _make_card(j, Path(tmp) / f"{rid}-{j.key}.png", settings)
            att = _upload(rid, path, "image/png", clients)
            j.attachment_id, j.urls = att.get("id"), [att.get("url", "")]


def _media_field(jobs: list[media.ImageJob]) -> list[dict[str, str]]:
    """Ordered attachments: uploaded files by id (kept as they are), everything else by URL (Airtable copies it)."""
    return [{"id": j.attachment_id} if j.attachment_id else {"url": j.urls[0]} for j in jobs if j.urls]


def _image_ext(url: str) -> str:
    suffix = Path(url.split("?")[0]).suffix.lower()
    return suffix if suffix in (".jpg", ".jpeg", ".png", ".webp") else ".jpg"


def _video_jobs(scenes: list[dict[str, Any]], settings: Settings) -> list[media.ImageJob]:
    ratio = settings.section("media").get("slideshow_aspect_ratio", "9:16")
    use_ai = ai_images(settings)
    jobs = []
    for n, sc in enumerate(scenes, 1):
        if sc.get("product_image_url"):
            jobs.append(media.ImageJob(f"scene-{n}", f"product photo: {sc.get('product_handle', '')}", ratio,
                                       direct_url=sc["product_image_url"]))
        elif not use_ai:
            jobs.append(_card(f"scene-{n}", sc.get("on_screen_text") or sc.get("visual", ""), "", ratio))
        else:
            prompt = sc.get("image_prompt") or sc.get("visual") or sc.get("on_screen_text") or "an editorial car image"
            prompt += "\nNo text, letters or numbers in the image."
            jobs.append(media.ImageJob(f"scene-{n}", media.styled(prompt, settings), ratio))
    return jobs


def _build_video(rid: str, fields: dict[str, Any], settings: Settings, clients: _Clients) -> dict[str, Any]:
    """Scene images -> MP4 (ffmpeg) -> hosted (Airtable when you post yourself, else Blotato)."""
    scenes = json.loads(fields.get("Video Scenes") or "[]")
    jobs = _video_jobs(scenes, settings)
    ai_jobs = _render(jobs, settings, clients)
    errors = [f"{j.key}: {j.error}" for j in jobs if j.error]
    if errors:
        raise RuntimeError("; ".join(errors))
    seconds = video.scene_seconds(scenes, float(settings.section("generation").get("reel_seconds", 30)))
    with video.tempdir() as tmp:
        tmp = Path(tmp)
        shots = []
        for n, (job, sc, secs) in enumerate(zip(jobs, scenes, seconds), 1):
            if job.card:  # the card already shows the scene's text
                shots.append(video.Shot(_make_card(job, tmp / f"scene-{n}.png", settings), secs, "", "cover"))
                continue
            img = video.download(job.urls[0], tmp / f"scene-{n}{_image_ext(job.urls[0])}")
            shots.append(video.Shot(img, secs, sc.get("on_screen_text", ""), "cover" if job.is_ai else "contain"))
        # Into Airtable either way: you can watch it there, and Blotato copies it from there when posting.
        limit = float(video.cfg(settings).get("max_mb_airtable", 4.8))
        mp4 = video.build(shots, tmp / f"{rid}.mp4", settings, seed=rid, max_mb=limit)
        att = _upload(rid, mp4, "video/mp4", clients)
        hosted = {"Media": [{"id": att.get("id")}]}
    return {
        **hosted,
        "Media URLs": "\n".join(j.urls[0] for j in jobs if j.urls) or None,
        "Image Prompts Used": "\n\n".join(f"[{j.key}] {j.prompt}" for j in jobs),
        "AI Images": len(ai_jobs),
    }


def auto_video(fields: dict[str, Any], settings: Settings) -> bool:
    return (video.enabled(settings) and fields.get("Format") in video.auto_formats(settings)
            and bool(fields.get("Video Scenes")))


def how_to_post(fields: dict[str, Any], items: int, ai_count: int) -> str:
    """Step-by-step instructions for posting this record yourself."""
    fmt = fields.get("Format")
    n = f"{items} image{'s' if items != 1 else ''}"
    steps = {
        "instagram_carousel": [f"Download the {n} in Media (in order).",
                               f"Instagram → + → Post → select all {items}, in the same order → Next.",
                               "Optional: add a song from Instagram's music library.",
                               "Paste the Post Text as the caption → Share."],
        "instagram_single": ["Download the image in Media.", "Instagram → + → Post → select it → Next.",
                             "Paste the Post Text as the caption → Share."],
        "instagram_reel": ["Download the video in Media.", "Instagram → + → Reel → select the video → Next.",
                           "Add a trending sound from Instagram's library (turn the video's own audio down if it "
                           "has music).", "Paste the Post Text as the caption → Share."],
        "tiktok_slideshow": [f"Download the {n} in Media (in order).",
                             f"TikTok → + → Upload → Photos → select all {items}, in order → Next.",
                             "Add a trending sound.",
                             f"Title: {(fields.get('Hook') or '')[:90]}",
                             "Paste the Post Text as the description → Post."],
        "tiktok_video": ["Download the video in Media.", "TikTok → + → Upload → select the video → Next.",
                         "Add a trending sound (turn the original sound down if the video has music).",
                         "Paste the Post Text as the description → Post."],
    }.get(fmt, ["Download the media.", "Post it on the platform with the Post Text as the caption."])
    if ai_count and fields.get("Platform") == "tiktok":
        steps.insert(-1, "More options → turn on \"AI-generated content\" (some images are AI-made; TikTok requires it).")
    elif ai_count:
        steps.insert(-1, "Some images are AI-made: add Instagram's \"AI info\" label if it asks.")
    if fields.get("Product URLs"):
        steps.append(f"Check your bio link goes to your store (this post features: "
                     f"{fields['Product URLs'].splitlines()[0]}).")
    steps.append("Afterwards: set Status to Published and paste the post's link into Post URL.")
    return "\n".join(f"{i}. {step}" for i, step in enumerate(steps, 1))


def generate_media(settings: Settings, *, content_record_id: str | None = None,
                   at: Airtable | None = None, kie: media.KieAI | None = None, blotato=None) -> dict[str, Any]:
    """Images for Draft queue records (or one record); Reels / TikToks / Shorts are built from scene stills."""
    at = at or settings.airtable()
    queue_t = settings.table("content")
    cfg = settings.section("media")
    clients = _Clients(settings, kie, blotato, at)
    manual = settings.manual_posting
    if content_record_id:
        records = [at.get(queue_t, content_record_id)]
    else:
        records = at.list(queue_t, formula=f"{{Status}}={formula_str(DRAFT)}",
                          max_records=int(cfg.get("max_records_per_run", 10)))
    summary = {"records": 0, "images": 0, "videos": 0, "failed": []}
    slots: dict[str, int] = {}  # posts given a posting time so far, per platform

    def ready(fields: dict[str, Any]) -> dict[str, Any]:
        platform = FORMATS.get(fields.get("Format"), {}).get("platform")
        n = slots[platform] = slots.get(platform, -1) + 1
        return ready_fields(settings, platform, n)

    def done(rid: str, fields: dict[str, Any], out: dict[str, Any], items: int) -> None:
        extra = {"How To Post": how_to_post(fields, items, int(out.get("AI Images") or 0))} if manual else {}
        at.update(queue_t, rid, {**ready(fields), **out, **extra, "Error": ""})
        summary["records"] += 1

    for rec in records:
        rid, fields = rec["id"], rec["fields"]
        kind = FORMATS.get(fields.get("Format"), {}).get("media")
        if kind == "video":
            if not auto_video(fields, settings):  # long-form, or videos switched off: you film these
                at.update(queue_t, rid, {"Status": NEEDS_VIDEO})
                summary["records"] += 1
                continue
            at.update(queue_t, rid, {"Status": "Rendering"})
            try:
                out = _build_video(rid, fields, settings, clients)
            except ConfigError:
                at.update(queue_t, rid, {"Status": DRAFT})
                raise
            except Exception as exc:
                log.exception("Video build failed for %s", rid)
                at.update(queue_t, rid, {"Status": FAILED, "Error": f"video: {exc}"[:1000]})
                summary["failed"].append(rid)
                continue
            done(rid, fields, out, 1)
            summary["videos"] += 1
            continue
        if kind is None:  # text-only (X threads)
            at.update(queue_t, rid, ready(fields))
            summary["records"] += 1
            continue
        jobs = _image_jobs(fields, settings)
        if not jobs:
            at.update(queue_t, rid, {"Status": FAILED, "Error": "No image prompt to render"})
            summary["failed"].append(rid)
            continue
        at.update(queue_t, rid, {"Status": "Rendering"})
        try:
            ai_jobs = _render(jobs, settings, clients)
            _host_cards(rid, jobs, settings, clients)
        except ConfigError:
            at.update(queue_t, rid, {"Status": DRAFT})
            raise
        except Exception as exc:
            log.exception("Image step failed for %s", rid)
            at.update(queue_t, rid, {"Status": FAILED, "Error": str(exc)[:1000]})
            summary["failed"].append(rid)
            continue
        errors = [f"{j.key}: {j.error}" for j in jobs if j.error]
        urls = [j.urls[0] for j in jobs if j.urls]
        if errors:
            at.update(queue_t, rid, {"Status": FAILED, "Error": "; ".join(errors)[:1000],
                                     "Media URLs": "\n".join(urls) or None})
            summary["failed"].append(rid)
            continue
        done(rid, fields, {
            "Media URLs": "\n".join(urls),
            "Media": _media_field(jobs),  # Airtable keeps copies, so links outlive Kie's expiry
            "Image Prompts Used": "\n\n".join(f"[{j.key}] {j.prompt}" for j in jobs),
            "AI Images": len(ai_jobs),
        }, len(jobs))
        summary["images"] += len(urls)
    return summary
