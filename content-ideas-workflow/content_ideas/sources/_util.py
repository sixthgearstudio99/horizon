"""Helpers shared by the source adapters.

Apify actors are maintained by third parties and their output field names
drift over time, so normalisers look a value up under several candidate keys
(dot paths allowed) instead of trusting one exact schema.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Iterable

from apify_client import ApifyClient

log = logging.getLogger(__name__)


def pick(item: dict[str, Any], *paths: str, default: Any = None) -> Any:
    """Return the first non-empty value found under any of the dot paths."""
    for path in paths:
        node: Any = item
        for part in path.split("."):
            if isinstance(node, dict):
                node = node.get(part)
            elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                node = node[int(part)]
            else:
                node = None
                break
        if node not in (None, "", [], {}):
            return node
    return default


_NUM = re.compile(r"([\d.,]+)\s*([kmb])?", re.I)


def to_int(value: Any) -> int | None:
    """Parse 12345, "12,345", "12.3K", "1.2M views" -> int."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    match = _NUM.search(str(value))
    if not match:
        return None
    number = match.group(1).replace(",", "")
    try:
        result = float(number)
    except ValueError:
        return None
    multiplier = {"k": 1e3, "m": 1e6, "b": 1e9}.get((match.group(2) or "").lower(), 1)
    return int(result * multiplier)


def to_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value  # ms or s epoch
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        for fmt in ("%Y-%m-%d", "%Y%m%d", "%d/%m/%Y"):
            try:
                parsed = datetime.strptime(text[: len(fmt) + 2], fmt)
                break
            except ValueError:
                continue
        else:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def first_line(text: str, limit: int = 120) -> str:
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def run_actor(token: str, actor_id: str, run_input: dict[str, Any], max_items: int | None = None) -> list[dict]:
    """Run an Apify actor synchronously and return its dataset items."""
    client = ApifyClient(token)
    log.info("Running Apify actor %s", actor_id)
    run = client.actor(actor_id).call(run_input=run_input, max_items=max_items)
    if run is None:
        raise RuntimeError(f"Apify actor {actor_id} did not return a run")
    status = str(getattr(run, "status", "")).upper()
    if "SUCCEEDED" not in status:
        raise RuntimeError(f"Apify actor {actor_id} finished with status {status}: {getattr(run, 'status_message', '')}")
    items = list(client.dataset(run.default_dataset_id).iterate_items())
    log.info("Actor %s returned %d items", actor_id, len(items))
    return items


def dedupe(items: Iterable[Any]) -> list[Any]:
    seen: set[str] = set()
    out = []
    for item in items:
        if item.id in seen:
            continue
        seen.add(item.id)
        out.append(item)
    return out
