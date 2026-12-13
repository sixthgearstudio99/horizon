"""Kie.ai image generation client ("Key/Kai AI").

Kie.ai exposes every model through two endpoints:
  POST {base}/jobs/createTask   {"model": ..., "input": {...}, "callBackUrl"?: ...}
       -> {"code": 200, "msg": "success", "data": {"taskId": "..."}}
  GET  {base}/jobs/recordInfo?taskId=...
       -> {"code": 200, "data": {"state": "waiting|queuing|generating|success|fail",
                                 "resultJson": "{\"resultUrls\": [...]}", "failMsg": ...}}
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from .config import Settings
from .net import APIError, check, session

log = logging.getLogger(__name__)

DEFAULT_BASE = "https://api.kie.ai/api/v1"


@dataclass
class ImageJob:
    """One requested image; filled in as the task progresses."""
    key: str                      # e.g. "slide-3"
    prompt: str
    aspect_ratio: str
    task_id: str | None = None
    urls: list[str] = field(default_factory=list)
    error: str | None = None
    direct_url: str | None = None  # an existing image (e.g. a product photo): used as-is, not rendered
    card: dict[str, str] | None = None  # {"headline", "body"}: a free brand text card (cards.py)
    attachment_id: str | None = None    # set once a locally made file is uploaded to Airtable

    @property
    def is_ai(self) -> bool:
        return not self.direct_url and not self.card


class KieAI:
    def __init__(self, api_key: str, base_url: str = DEFAULT_BASE):
        self.base = base_url.rstrip("/")
        self.http = session(retry_posts=False)  # a retried createTask would bill twice
        self.http.headers.update({"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})

    @staticmethod
    def _unwrap(body: Any) -> dict:
        if not isinstance(body, dict) or body.get("code") not in (200, "200"):
            msg = body.get("msg") if isinstance(body, dict) else body
            raise APIError("Kie.ai", body.get("code") if isinstance(body, dict) else None, str(msg))
        return body.get("data") or {}

    def create_task(self, model: str, inputs: dict[str, Any], callback_url: str | None = None) -> str:
        payload: dict[str, Any] = {"model": model, "input": inputs}
        if callback_url:
            payload["callBackUrl"] = callback_url
        data = self._unwrap(check("Kie.ai", self.http.post(f"{self.base}/jobs/createTask", json=payload, timeout=60)))
        task_id = data.get("taskId")
        if not task_id:
            raise APIError("Kie.ai", None, f"no taskId in response: {data}")
        return task_id

    def task_status(self, task_id: str) -> tuple[str, list[str], str | None]:
        """Returns (state, result_urls, fail_message)."""
        resp = self.http.get(f"{self.base}/jobs/recordInfo", params={"taskId": task_id}, timeout=60)
        data = self._unwrap(check("Kie.ai", resp))
        state = str(data.get("state") or "").lower()
        urls: list[str] = []
        if data.get("resultJson"):
            try:
                urls = json.loads(data["resultJson"]).get("resultUrls") or []
            except (ValueError, AttributeError):
                log.warning("Unparseable resultJson for task %s", task_id)
        return state, urls, data.get("failMsg")

    def run(self, jobs: list[ImageJob], *, model: str, extra_input: dict[str, Any], resolution: str,
            output_format: str, poll_interval: float = 6, timeout: float = 600,
            max_prompt_chars: int = 0) -> list[ImageJob]:
        """Submit all jobs, then poll until each succeeds, fails or times out.

        resolution "" leaves it out (models without the field); max_prompt_chars > 0 trims long prompts.
        """
        for job in jobs:
            if job.direct_url or job.card:
                if job.direct_url:
                    job.urls = [job.direct_url]
                continue
            prompt =job.prompt[:max_prompt_chars] if max_prompt_chars > 0 else job.prompt
            inputs = {"prompt": prompt, "aspect_ratio": job.aspect_ratio, "output_format": output_format}
            if resolution:
                inputs["resolution"] = resolution
            inputs.update(extra_input)
            try:
                job.task_id = self.create_task(model, inputs)
                log.info("Kie.ai task %s submitted for %s", job.task_id, job.key)
            except Exception as exc:
                job.error = f"submit failed: {exc}"
                log.error("Kie.ai submit failed for %s: %s", job.key, exc)

        pending = [j for j in jobs if j.task_id and not j.error]
        deadline = time.monotonic() + timeout
        while pending:
            time.sleep(poll_interval)
            for job in list(pending):
                try:
                    state, urls, fail = self.task_status(job.task_id)
                except Exception as exc:  # transient poll errors: try again next round
                    log.warning("Polling %s failed: %s", job.task_id, exc)
                    continue
                if state == "success":
                    job.urls = urls
                    if not urls:
                        job.error = "task succeeded but returned no image URLs"
                    pending.remove(job)
                elif state == "fail":
                    job.error = fail or "generation failed"
                    pending.remove(job)
            if pending and time.monotonic() > deadline:
                for job in pending:
                    job.error = f"timed out after {timeout:.0f}s (task {job.task_id})"
                break
        return jobs


def client(settings: Settings) -> KieAI:
    cfg = settings.section("media")
    return KieAI(settings.require_env("KEY_AI_API_KEY"), cfg.get("base_url", DEFAULT_BASE))


def styled(prompt: str, settings: Settings) -> str:
    style = settings.section("media").get("brand_style", "").strip()
    return f"{prompt.strip()}\n\nStyle: {style}" if style else prompt.strip()
