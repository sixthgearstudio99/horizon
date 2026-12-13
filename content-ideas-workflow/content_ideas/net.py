"""Shared HTTP helpers: a requests session with retry/backoff and a typed error."""

from __future__ import annotations

import logging
import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)

USER_AGENT = "sixth-gear-content-machine/2.0"


class APIError(RuntimeError):
    def __init__(self, service: str, status: int | None, message: str):
        super().__init__(f"{service} API error{f' {status}' if status else ''}: {message}")
        self.service, self.status = service, status


def session(retry_posts: bool = False) -> requests.Session:
    """Session that retries 429/5xx with exponential backoff.

    POSTs are only retried when `retry_posts` is set: retrying a "create post"
    call after a timeout could publish twice, so publishing clients leave it off.
    """
    methods = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE", "PATCH"}
    if retry_posts:
        methods.add("POST")
    retry = Retry(
        total=5, connect=3, read=2, backoff_factor=1.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(methods), respect_retry_after_header=True, raise_on_status=False,
    )
    s = requests.Session()
    adapter = HTTPAdapter(max_retries=retry)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers["User-Agent"] = USER_AGENT
    return s


def check(service: str, resp: requests.Response) -> Any:
    """Raise APIError on a non-2xx response, else return parsed JSON (or {})."""
    if resp.status_code >= 400:
        raise APIError(service, resp.status_code, resp.text[:500])
    if not resp.content:
        return {}
    try:
        return resp.json()
    except ValueError as exc:
        raise APIError(service, resp.status_code, f"non-JSON response: {resp.text[:200]}") from exc


def poll(fn, *, interval: float, timeout: float, what: str):
    """Call fn() until it returns a non-None value or the timeout passes."""
    deadline = time.monotonic() + timeout
    delay = interval
    while True:
        result = fn()
        if result is not None:
            return result
        if time.monotonic() > deadline:
            raise TimeoutError(f"Timed out after {timeout:.0f}s waiting for {what}")
        time.sleep(delay)
        delay = min(delay * 1.3, 30)
