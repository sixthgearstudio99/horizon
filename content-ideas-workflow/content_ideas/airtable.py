"""Minimal Airtable REST client: list (with formula + paging), create, update, upsert."""

from __future__ import annotations

import logging
import time
from typing import Any, Iterable
from urllib.parse import quote

from .net import check, session

log = logging.getLogger(__name__)

API = "https://api.airtable.com/v0"
CONTENT_API = "https://content.airtable.com/v0"  # direct file uploads (max 5 MB per file)
UPLOAD_LIMIT = 5 * 1024 * 1024
BATCH = 10           # Airtable's per-request record limit
MIN_INTERVAL = 0.22  # stay under 5 requests/second per base


def formula_str(value: str) -> str:
    """Quote a value for use inside an Airtable formula string."""
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


class Airtable:
    def __init__(self, token: str, base_id: str):
        self.base_id = base_id
        self.http = session(retry_posts=False)
        self.http.headers.update({"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        self._last = 0.0

    def _url(self, table: str, record_id: str | None = None) -> str:
        url = f"{API}/{self.base_id}/{quote(table, safe='')}"
        return f"{url}/{record_id}" if record_id else url

    def _throttle(self) -> None:
        wait = MIN_INTERVAL - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    # ---------------------------------------------------------------- reads
    def list(self, table: str, formula: str | None = None, max_records: int | None = None,
             sort: list[tuple[str, str]] | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"pageSize": 100}
        if formula:
            params["filterByFormula"] = formula
        if max_records:
            params["maxRecords"] = max_records
        for i, (field, direction) in enumerate(sort or []):
            params[f"sort[{i}][field]"] = field
            params[f"sort[{i}][direction]"] = direction
        records: list[dict[str, Any]] = []
        while True:
            self._throttle()
            data = check("Airtable", self.http.get(self._url(table), params=params, timeout=60))
            records += data.get("records", [])
            if not data.get("offset") or (max_records and len(records) >= max_records):
                return records
            params["offset"] = data["offset"]

    def get(self, table: str, record_id: str) -> dict[str, Any]:
        self._throttle()
        return check("Airtable", self.http.get(self._url(table, record_id), timeout=60))

    # --------------------------------------------------------------- writes
    def _batched(self, method: str, table: str, records: list[dict], extra: dict | None = None,
                 created: list[str] | None = None) -> list[dict]:
        out: list[dict] = []
        for start in range(0, len(records), BATCH):
            body = {"records": records[start:start + BATCH], "typecast": True, **(extra or {})}
            self._throttle()
            resp = self.http.request(method, self._url(table), json=body, timeout=60)
            data = check("Airtable", resp)
            out += data.get("records", [])
            if created is not None:
                created += data.get("createdRecords", [])
        return out

    def create(self, table: str, fields_list: Iterable[dict]) -> list[dict]:
        return self._batched("POST", table, [{"fields": clean(f)} for f in fields_list])

    def update(self, table: str, record_id: str, fields: dict) -> dict:
        return self._batched("PATCH", table, [{"id": record_id, "fields": clean(fields)}])[0]

    def upsert(self, table: str, fields_list: Iterable[dict], merge_on: list[str]) -> tuple[list[dict], set[str]]:
        """Create-or-update keyed on `merge_on`. Returns (records, ids of newly created records)."""
        created: list[str] = []
        records = self._batched("PATCH", table, [{"fields": clean(f)} for f in fields_list],
                                {"performUpsert": {"fieldsToMergeOn": merge_on}}, created)
        return records, set(created)

    def upload_attachment(self, record_id: str, field: str, data: bytes, filename: str,
                          content_type: str) -> dict[str, Any]:
        """Upload a file straight into an attachment field (appended). Returns the new attachment
        ({"id", "url", "filename", ...}). POST content.airtable.com/v0/{base}/{record}/{field}/uploadAttachment
        """
        import base64
        if len(data) > UPLOAD_LIMIT:
            raise ValueError(f"{filename} is {len(data) / 1e6:.1f} MB; Airtable uploads are limited to 5 MB")
        self._throttle()
        url = f"{CONTENT_API}/{self.base_id}/{record_id}/{quote(field, safe='')}/uploadAttachment"
        body = {"contentType": content_type, "filename": filename, "file": base64.b64encode(data).decode()}
        resp = check("Airtable", self.http.post(url, json=body, timeout=180))
        # The response's fields are keyed by field id; find our file by its (unique) filename.
        for value in (resp.get("fields") or {}).values():
            for att in value if isinstance(value, list) else []:
                if isinstance(att, dict) and att.get("filename") == filename:
                    return att
        raise RuntimeError(f"Airtable upload of {filename} returned no attachment")

    def update_many(self, table: str, updates: list[tuple[str, dict]]) -> list[dict]:
        return self._batched("PATCH", table, [{"id": rid, "fields": clean(f)} for rid, f in updates])


def clean(fields: dict) -> dict:
    """Drop None values so they don't overwrite existing data."""
    return {k: v for k, v in fields.items() if v is not None}
