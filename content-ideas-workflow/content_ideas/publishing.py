"""Stage 5: formula-driven publishing of Content Queue records through the Blotato API.

A Content Queue record goes out when its Airtable formula field says so:

    ready_to_post = IF(AND({Status}="Approved", {Post Date}, NOT(IS_AFTER({Post Date}, NOW()))),
                       "POST_NOW", "WAIT")

`publish` selects records with `{ready_to_post}='POST_NOW'` (configurable as publishing.ready_formula),
re-checks Status and Post Date in Python, claims each record, and posts it immediately: the Post Date
in Airtable is the schedule, so Blotato is not asked to schedule again.

Blotato (https://backend.blotato.com, header `blotato-api-key`):
  GET  /v2/users/me/accounts?platform=...       -> {"items": [{"id", "username", "fullname", ...}]}
  POST /v2/media      {"url": "<public url>"}   -> {"url": "<blotato-hosted url>"}
  POST /v2/posts      {"post": {"accountId", "content": {"platform", "text", "mediaUrls", "additionalPosts"?},
                                "target": {"targetType", ...platform fields}},
                       "scheduledTime"?: ISO-8601, "useNextFreeSlot"?: bool}
                                                -> {"postSubmissionId": "..."}
  GET  /v2/posts/{postSubmissionId}             -> {"status": "in-progress|published|failed",
                                                    "publicUrl"?, "errorMessage"?}
Instagram picks single image vs carousel from the number of mediaUrls; Reels set target.mediaType "reel".
TikTok: target {targetType: "tiktok", privacyLevel, disabledComments/Duet/Stitch, isBrandedContent,
isYourBrand, isAiGenerated, autoAddMusic, isDraft}; several images = a photo slideshow, which also takes
a title (TikTok shows up to 90 characters).
X threads: the first tweet is content.text, the rest go in content.additionalPosts [{text, mediaUrls}].
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .airtable import Airtable
from .config import ConfigError, Settings
from .generation import APPROVED, FORMATS
from .net import APIError, check, session

log = logging.getLogger(__name__)

BASE = "https://backend.blotato.com"
PUBLISHING, SCHEDULED, PUBLISHED, FAILED = "Publishing", "Scheduled", "Published", "Failed"
POST_NOW = "POST_NOW"
DEFAULT_READY_FORMULA = "{ready_to_post}='POST_NOW'"
TWEET_LIMIT = 280

ACCOUNT_ENV = {
    "instagram": "BLOTATO_INSTAGRAM_ACCOUNT_ID",
    "linkedin": "BLOTATO_LINKEDIN_ACCOUNT_ID",
    "youtube": "BLOTATO_YOUTUBE_ACCOUNT_ID",
    "twitter": "BLOTATO_TWITTER_ACCOUNT_ID",
    "tiktok": "BLOTATO_TIKTOK_ACCOUNT_ID",
}
TAG_LIMITS = {"linkedin": 5, "tiktok": 5}  # a few hashtags read better than a wall on these


class NotReady(ValueError):
    """The record is not due: wrong Status, no Post Date, or a Post Date in the future."""


class Blotato:
    def __init__(self, api_key: str, base_url: str = BASE):
        self.base = base_url.rstrip("/")
        self.http = session(retry_posts=False)  # never auto-retry a publish
        self.http.headers.update({"blotato-api-key": api_key, "Content-Type": "application/json"})

    def accounts(self, platform: str | None = None) -> list[dict[str, Any]]:
        params = {"platform": platform} if platform else None
        return check("Blotato", self.http.get(f"{self.base}/v2/users/me/accounts", params=params,
                                              timeout=60)).get("items", [])

    def upload_media(self, url: str) -> str:
        data = check("Blotato", self.http.post(f"{self.base}/v2/media", json={"url": url}, timeout=180))
        hosted = data.get("url") or data.get("publicUrl")
        if not hosted:
            raise APIError("Blotato", None, f"media upload returned no url: {data}")
        return hosted

    def create_post(self, body: dict[str, Any]) -> str:
        data = check("Blotato", self.http.post(f"{self.base}/v2/posts", json=body, timeout=120))
        sid = data.get("postSubmissionId") or data.get("id")
        if not sid:
            raise APIError("Blotato", None, f"no postSubmissionId in response: {data}")
        return sid

    def post_status(self, submission_id: str) -> dict[str, Any]:
        return check("Blotato", self.http.get(f"{self.base}/v2/posts/{submission_id}", timeout=60))


def client(settings: Settings) -> Blotato:
    return Blotato(settings.require_env("BLOTATO_API_KEY"), settings.section("publishing").get("base_url", BASE))


# ------------------------------------------------------------------ readiness
def parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def ahead(settings: Settings) -> timedelta:
    """How far ahead posts are handed to Blotato with a scheduledTime ([publishing] schedule_ahead_hours)."""
    return timedelta(hours=float(settings.section("publishing").get("schedule_ahead_hours", 0)))


def check_ready(fields: dict[str, Any], settings: Settings, now: datetime | None = None) -> None:
    """Python mirror of the ready_to_post formula; guards against a mis-built Airtable formula."""
    cfg = settings.section("publishing")
    field = cfg.get("ready_field", "ready_to_post")
    if field in fields and fields[field] != POST_NOW and not ahead(settings):
        raise NotReady(f"{field} is {fields[field]!r}")
    if fields.get("Status") != APPROVED:
        raise NotReady(f"Status is {fields.get('Status')!r}, not {APPROVED!r}")
    when = parse_time(fields.get(cfg.get("post_date_field", "Post Date")))
    if when is None:
        raise NotReady("Post Date is empty")
    if when > (now or datetime.now(timezone.utc)) + ahead(settings):
        raise NotReady(f"Post Date {when.isoformat()} is in the future")


# ------------------------------------------------------------------ request body
def _tags(fields: dict[str, Any], limit: int | None = None) -> list[str]:
    tags = (fields.get("Hashtags") or "").split()
    return tags[:limit] if limit is not None else tags


def post_text(fields: dict[str, Any], platform: str) -> str:
    caption = (fields.get("Caption") or "").strip()
    tags = _tags(fields, TAG_LIMITS.get(platform))
    return f"{caption}\n\n{' '.join(tags)}".strip() if tags else caption


def split_thread(text: str | None) -> list[str]:
    return [t.strip() for t in re.split(r"\n\s*-{3,}\s*\n", text or "") if t.strip()]


def thread_posts(fields: dict[str, Any]) -> list[str]:
    """First tweet (caption + hashtags that fit) followed by the Thread field's tweets."""
    first = (fields.get("Caption") or fields.get("Hook") or "").strip()
    for tag in _tags(fields, 2):  # at most two hashtags on X, and only if they fit
        if len(first) + len(tag) + 1 <= TWEET_LIMIT:
            first = f"{first} {tag}" if tag not in first else first
    tweets = [first] + split_thread(fields.get("Thread"))
    too_long = [n for n, t in enumerate(tweets, 1) if len(t) > TWEET_LIMIT]
    if not first:
        raise ValueError("X thread has no first tweet (Caption is empty)")
    if too_long:
        raise ValueError(f"Tweet(s) {too_long} exceed {TWEET_LIMIT} characters; shorten them in Airtable")
    return tweets


def media_sources(fields: dict[str, Any]) -> list[str]:
    """Prefer a human-supplied video, then Airtable attachments (fresh signed URLs), then Kie URLs."""
    if fields.get("Video URL"):
        return [u.strip() for u in str(fields["Video URL"]).split() if u.strip()]
    attachments = [a.get("url") for a in fields.get("Media") or [] if a.get("url")]
    if attachments:
        return attachments
    return [u.strip() for u in (fields.get("Media URLs") or "").splitlines() if u.strip()]


def build_body(fields: dict[str, Any], media_urls: list[str], settings: Settings) -> dict[str, Any]:
    fmt = fields.get("Format")
    if fmt not in FORMATS:
        raise ValueError(f"Unknown Format {fmt!r}")
    platform = FORMATS[fmt]["platform"]
    cfg = settings.section("publishing")
    account_id = settings.env(ACCOUNT_ENV[platform])
    if not account_id:
        raise ConfigError(f"{ACCOUNT_ENV[platform]} is not set (run: python -m content_ideas accounts)")
    if platform in ("instagram", "youtube", "tiktok") and not media_urls:
        hint = " Add the edited video's public URL to the 'Video URL' field." \
            if FORMATS[fmt]["media"] == "video" else ""
        raise ValueError(f"{fmt} needs media before it can be published.{hint}")

    target: dict[str, Any] = {"targetType": platform}
    content: dict[str, Any] = {"platform": platform, "mediaUrls": media_urls}
    if platform == "twitter":
        tweets = thread_posts(fields)
        content["text"] = tweets[0]
        if len(tweets) > 1:
            content["additionalPosts"] = [{"text": t, "mediaUrls": []} for t in tweets[1:]]
    else:
        content["text"] = post_text(fields, platform)
    if fmt == "instagram_reel":
        target["mediaType"] = "reel"
    if platform == "linkedin" and settings.env("BLOTATO_LINKEDIN_PAGE_ID"):
        target["pageId"] = settings.env("BLOTATO_LINKEDIN_PAGE_ID")
    if platform == "tiktok":
        target.update({
            "privacyLevel": cfg.get("tiktok_privacy", "PUBLIC_TO_EVERYONE"),
            "disabledComments": False,
            "disabledDuet": False,
            "disabledStitch": False,
            "isBrandedContent": False,
            "isYourBrand": bool(cfg.get("tiktok_is_your_brand", True)),
            # Labelled AI-generated when the setting says so or any image in the post was AI-rendered.
            "isAiGenerated": bool(cfg.get("tiktok_ai_generated", False)) or int(fields.get("AI Images") or 0) > 0,
            "autoAddMusic": fmt == "tiktok_slideshow" and bool(cfg.get("tiktok_slideshow_auto_music", True)),
            "isDraft": bool(cfg.get("tiktok_post_as_draft", False)),
        })
        if fmt == "tiktok_slideshow":
            target["title"] = (fields.get("Hook") or "")[:90]
    if platform == "youtube":
        target.update({
            "title": (fields.get("YouTube Title") or fields.get("Hook") or "")[:100],
            "privacyStatus": cfg.get("youtube_privacy", "public"),
            "shouldNotifySubscribers": bool(cfg.get("youtube_notify_subscribers", True)),
            "isMadeForKids": False,
            "containsSyntheticMedia": bool(cfg.get("youtube_contains_synthetic_media", False)),
        })

    body: dict[str, Any] = {"post": {"accountId": account_id, "content": content, "target": target}}
    # The Post Date already elapsed (that is what POST_NOW means), so post now. Opt-in only:
    # hand the timing to Blotato's queue instead.
    # With schedule_ahead_hours, a Post Date still to come is passed on for Blotato to post at that time.
    when = parse_time(fields.get(cfg.get("post_date_field", "Post Date")))
    if cfg.get("use_next_free_slot", False):
        body["useNextFreeSlot"] = True
    elif when and when > datetime.now(timezone.utc) + timedelta(minutes=2):
        body["scheduledTime"] = when.isoformat().replace("+00:00", "Z")
    return body


# ------------------------------------------------------------------ stage
def publish(settings: Settings, *, content_record_id: str | None = None, at: Airtable | None = None,
            blotato: Blotato | None = None) -> dict[str, Any]:
    """Send POST_NOW queue records to Blotato, then refresh Scheduled ones."""
    if settings.manual_posting and blotato is None:
        from .pipeline import NothingToDo  # pipeline imports this module
        raise NothingToDo('Manual posting mode: you post from Airtable yourself ([publishing] mode = "manual", or no BLOTATO_API_KEY yet)')
    at = at or settings.airtable()
    queue_t = settings.table("content")
    blotato = blotato or client(settings)
    cfg = settings.section("publishing")

    if content_record_id:
        rec = at.get(queue_t, content_record_id)
        try:
            check_ready(rec["fields"], settings)
        except NotReady as exc:
            raise ConfigError(f"Record {content_record_id} is not ready to post: {exc}") from exc
        records = [rec]
    else:
        records = at.list(queue_t, formula=cfg.get("ready_formula", DEFAULT_READY_FORMULA),
                          max_records=int(cfg.get("max_posts_per_run", 10)), sort=[("Post Date", "asc")])

    summary: dict[str, Any] = {"submitted": 0, "skipped": 0, "failed": [], "status_updates": 0}
    for rec in records:
        rid, fields = rec["id"], rec["fields"]
        try:
            check_ready(fields, settings)
        except NotReady as exc:
            log.warning("Skipping %s: %s (check the ready_to_post formula)", rid, exc)
            summary["skipped"] += 1
            continue
        # Claim the record first so an overlapping run cannot publish it twice.
        at.update(queue_t, rid, {"Status": PUBLISHING})
        try:
            # Videos the machine built are already hosted by Blotato; everything else is uploaded now.
            hosted = [u if "blotato.com/" in u else blotato.upload_media(u) for u in media_sources(fields)]
            body = build_body(fields, hosted, settings)
            sid = blotato.create_post(body)
            at.update(queue_t, rid, {"Status": SCHEDULED, "Blotato Submission ID": sid, "Error": ""})
            summary["submitted"] += 1
            log.info("Record %s (%s) submitted to Blotato as %s", rid, fields.get("Format"), sid)
        except Exception as exc:
            log.exception("Publishing failed for %s", rid)
            at.update(queue_t, rid, {"Status": FAILED, "Error": str(exc)[:1000]})
            summary["failed"].append(rid)

    summary["status_updates"] = sync_status(settings, at, blotato)
    return summary


def sync_status(settings: Settings, at: Airtable, blotato: Blotato) -> int:
    """Move Scheduled records to Published / Failed using Blotato's post status."""
    queue_t = settings.table("content")
    changed = 0
    for rec in at.list(queue_t, formula=f"{{Status}}='{SCHEDULED}'", max_records=100):
        sid = rec["fields"].get("Blotato Submission ID")
        if not sid:
            continue
        try:
            status = blotato.post_status(sid)
        except Exception as exc:
            log.warning("Could not read Blotato status for %s: %s", sid, exc)
            continue
        state = status.get("status")
        if state == "published":
            at.update(queue_t, rec["id"], {"Status": PUBLISHED, "Post URL": status.get("publicUrl"),
                                           "Published At": datetime.now(timezone.utc).isoformat()})
            changed += 1
        elif state == "failed":
            at.update(queue_t, rec["id"], {"Status": FAILED, "Error": status.get("errorMessage") or "failed"})
            changed += 1
    return changed
