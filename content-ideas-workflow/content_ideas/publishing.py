"""Stage 4: publish approved Content Queue records through the Blotato API.

Blotato (https://backend.blotato.com, header `blotato-api-key`):
  GET  /v2/users/me/accounts?platform=...       -> {"items": [{"id", "username", "fullname", ...}]}
  POST /v2/media      {"url": "<public url>"}   -> {"url": "<blotato-hosted url>"}
  POST /v2/posts      {"post": {"accountId", "content": {"platform", "text", "mediaUrls"},
                                "target": {"targetType", ...platform fields}},
                       "scheduledTime"?: ISO-8601, "useNextFreeSlot"?: bool}
                                                -> {"postSubmissionId": "..."}
  GET  /v2/posts/{postSubmissionId}             -> {"status": "in-progress|published|failed",
                                                    "publicUrl"?, "errorMessage"?}
Instagram picks single image vs carousel from the number of mediaUrls; Reels set target.mediaType "reel".
"""

from __future__ import annotations

import logging
from typing import Any

from .airtable import Airtable, formula_str
from .config import Settings
from .generation import APPROVED, FORMATS
from .net import APIError, check, session

log = logging.getLogger(__name__)

BASE = "https://backend.blotato.com"
PUBLISHING, SCHEDULED, PUBLISHED, FAILED = "Publishing", "Scheduled", "Published", "Failed"

ACCOUNT_ENV = {
    "instagram": "BLOTATO_INSTAGRAM_ACCOUNT_ID",
    "linkedin": "BLOTATO_LINKEDIN_ACCOUNT_ID",
    "youtube": "BLOTATO_YOUTUBE_ACCOUNT_ID",
}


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


def post_text(fields: dict[str, Any], platform: str) -> str:
    caption = (fields.get("Caption") or "").strip()
    tags = (fields.get("Hashtags") or "").split()
    if platform == "linkedin":
        tags = tags[:5]  # LinkedIn: a few hashtags read better than a wall
    return f"{caption}\n\n{' '.join(tags)}".strip() if tags else caption


def media_sources(fields: dict[str, Any]) -> list[str]:
    """Prefer a human-supplied video, then Airtable attachments (fresh signed URLs), then Kie URLs."""
    if fields.get("Video URL"):
        return [u.strip() for u in str(fields["Video URL"]).split() if u.strip()]
    attachments = [a.get("url") for a in fields.get("Media") or [] if a.get("url")]
    if attachments:
        return attachments
    return [u.strip() for u in (fields.get("Media URLs") or "").splitlines() if u.strip()]


def build_body(fields: dict[str, Any], media_urls: list[str], settings: Settings) -> dict[str, Any]:
    fmt = fields["Format"]
    platform = FORMATS[fmt]["platform"]
    cfg = settings.section("publishing")
    account_id = settings.env(ACCOUNT_ENV[platform])
    if not account_id:
        raise ValueError(f"{ACCOUNT_ENV[platform]} is not set (run: python -m content_ideas accounts)")
    if platform in ("instagram", "youtube") and not media_urls:
        hint = " Add the edited video's public URL to the 'Video URL' field." if fmt in (
            "instagram_reel", "youtube_short") else ""
        raise ValueError(f"{fmt} needs media before it can be published.{hint}")

    target: dict[str, Any] = {"targetType": platform}
    if fmt == "instagram_reel":
        target["mediaType"] = "reel"
    if platform == "linkedin" and settings.env("BLOTATO_LINKEDIN_PAGE_ID"):
        target["pageId"] = settings.env("BLOTATO_LINKEDIN_PAGE_ID")
    if platform == "youtube":
        target.update({
            "title": (fields.get("YouTube Title") or fields.get("Hook") or "")[:100],
            "privacyStatus": cfg.get("youtube_privacy", "public"),
            "shouldNotifySubscribers": bool(cfg.get("youtube_notify_subscribers", True)),
            "isMadeForKids": False,
            "containsSyntheticMedia": bool(cfg.get("youtube_contains_synthetic_media", False)),
        })

    body: dict[str, Any] = {
        "post": {
            "accountId": account_id,
            "content": {"platform": platform, "text": post_text(fields, platform), "mediaUrls": media_urls},
            "target": target,
        }
    }
    when = fields.get("Scheduled Time")
    if when:
        body["scheduledTime"] = when if ("Z" in when or "+" in when) else f"{when}Z"
    elif cfg.get("use_next_free_slot", True):
        body["useNextFreeSlot"] = True
    return body


def publish(settings: Settings, *, content_record_id: str | None = None, at: Airtable | None = None,
            blotato: Blotato | None = None) -> dict[str, Any]:
    """Send Approved queue records to Blotato, then refresh Scheduled ones."""
    at = at or settings.airtable()
    queue_t = settings.table("content")
    blotato = blotato or client(settings)
    cfg = settings.section("publishing")

    if content_record_id:
        rec = at.get(queue_t, content_record_id)
        if rec["fields"].get("Status") != APPROVED:
            raise ValueError(f"Record {content_record_id} has Status "
                             f"{rec['fields'].get('Status')!r}; only Approved records are published")
        records = [rec]
    else:
        records = at.list(queue_t, formula=f"{{Status}}={formula_str(APPROVED)}",
                          max_records=int(cfg.get("max_posts_per_run", 10)))

    summary: dict[str, Any] = {"submitted": 0, "failed": [], "status_updates": 0}
    for rec in records:
        rid, fields = rec["id"], rec["fields"]
        # Claim the record first so an overlapping run cannot publish it twice.
        at.update(queue_t, rid, {"Status": PUBLISHING})
        try:
            hosted = [blotato.upload_media(u) for u in media_sources(fields)]
            body = build_body(fields, hosted, settings)
            sid = blotato.create_post(body)
            at.update(queue_t, rid, {"Status": SCHEDULED, "Blotato Submission ID": sid, "Error": ""})
            summary["submitted"] += 1
            log.info("Record %s submitted to Blotato as %s", rid, sid)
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
    for rec in at.list(queue_t, formula=f"{{Status}}={formula_str(SCHEDULED)}", max_records=100):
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
            at.update(queue_t, rec["id"], {"Status": PUBLISHED, "Post URL": status.get("publicUrl")})
            changed += 1
        elif state == "failed":
            at.update(queue_t, rec["id"], {"Status": FAILED, "Error": status.get("errorMessage") or "failed"})
            changed += 1
    return changed
