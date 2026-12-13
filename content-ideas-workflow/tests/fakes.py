"""In-memory stand-ins for Airtable, Kie.ai, Blotato and Claude used by the tests."""

from __future__ import annotations

import json
import re
from itertools import count

from content_ideas.media import ImageJob

_ids = count(1)


class FakeAirtable:
    def __init__(self):
        self.tables: dict[str, dict[str, dict]] = {}
        self.calls: list[tuple] = []

    def _t(self, table):
        return self.tables.setdefault(table, {})

    def _match(self, fields, formula):
        if not formula:
            return True
        m = re.fullmatch(r"\{(.+?)\}\s*(=|!=)\s*'(.*)'", formula)
        assert m, f"unsupported formula in fake: {formula}"
        name, op, value = m.groups()
        actual = fields.get(name) or ""
        return (actual == value) if op == "=" else (actual != value)

    def list(self, table, formula=None, max_records=None, sort=None):
        rows = [{"id": rid, "fields": dict(f)} for rid, f in self._t(table).items() if self._match(f, formula)]
        for field, direction in reversed(sort or []):
            rows.sort(key=lambda r: r["fields"].get(field) or 0, reverse=direction == "desc")
        return rows[:max_records] if max_records else rows

    def get(self, table, record_id):
        return {"id": record_id, "fields": dict(self._t(table)[record_id])}

    def create(self, table, fields_list):
        out = []
        for f in fields_list:
            rid = f"rec{next(_ids):05d}"
            self._t(table)[rid] = {k: v for k, v in f.items() if v is not None}
            out.append({"id": rid, "fields": dict(self._t(table)[rid])})
        return out

    def update(self, table, record_id, fields):
        self.calls.append(("update", table, record_id, fields))
        self._t(table)[record_id].update({k: v for k, v in fields.items() if v is not None})
        return {"id": record_id, "fields": dict(self._t(table)[record_id])}

    def update_many(self, table, updates):
        return [self.update(table, rid, f) for rid, f in updates]

    def upsert(self, table, fields_list, merge_on):
        out, created = [], set()
        for f in fields_list:
            key = tuple(f.get(k) for k in merge_on)
            existing = next((rid for rid, row in self._t(table).items()
                             if tuple(row.get(k) for k in merge_on) == key), None)
            if existing:
                out.append(self.update(table, existing, f))
            else:
                rec = self.create(table, [f])[0]
                created.add(rec["id"])
                out.append(rec)
        return out, created


class FakeKie:
    def __init__(self, fail_keys=()):
        self.fail_keys = set(fail_keys)
        self.calls = []

    def run(self, jobs: list[ImageJob], **kwargs):
        self.calls.append((jobs, kwargs))
        for n, job in enumerate(jobs):
            if job.key in self.fail_keys:
                job.error = "content policy"
            else:
                job.task_id = f"task{n}"
                job.urls = [f"https://tempfile.kie.ai/{job.key}.png"]
        return jobs


class FakeBlotato:
    def __init__(self, status="published"):
        self.uploaded, self.posts = [], []
        self.status = status

    def upload_media(self, url):
        self.uploaded.append(url)
        return url.replace("https://", "https://database.blotato.com/")

    def create_post(self, body):
        self.posts.append(body)
        return f"sub-{len(self.posts)}"

    def post_status(self, sid):
        return {"status": self.status, "publicUrl": f"https://www.instagram.com/p/CODE{sid[-1]}/"}


TOPIC = "behind_the_scenes"


class FakeClaude:
    def __init__(self, *_a, **_k):
        self.calls = []

    def json_call(self, *, system, prompt, schema, effort="medium", max_tokens=32000):
        props = schema["properties"]
        self.calls.append((sorted(props), effort, system))
        if "scores" in props:
            ids = [d["id"] for d in json.loads(prompt.split("<items>")[1].split("</items>")[0])]
            return {"scores": [{"id": i, "virality_score": 8, "relevance_score": 9, "topic": TOPIC,
                                "key_summary": f"Summary {i}", "content_angle": "Do a BTS version"} for i in ids]}
        if "concepts" in props:
            fmt = ["short_form_hook", "linkedin_thought_leadership", "youtube_tutorial", "newsletter_highlight",
                   "short_form_hook"]
            return {
                "week_headline": "AI-assisted lean shoots are winning",
                "executive_summary": "Lean crews + AI edit tools dominate attention this week.",
                "youtube_insights": ["BTS breakdowns of lean shoots outperform."],
                "linkedin_insights": ["Lost-pitch stories drive comments."],
                "concepts": [{
                    "format": f, "working_title": f"Concept {n} <b>&</b>", "platforms": ["LinkedIn"],
                    "hook": "We shot this with three people.", "concept": "A concept.",
                    "outline": ["Beat 1", "Beat 2"], "why_now": "Because.", "production_notes": "One FX3.",
                    "call_to_action": "Book a call.", "effort": "low", "inspired_by": ["https://example.com/a"],
                } for n, f in enumerate(fmt, 1)],
            }
        if "angle" in props:  # copy package
            formats = props["posts"]["items"]["properties"]["format"]["enum"]
            posts = []
            for f in formats:
                posts.append({
                    "format": f, "hook": f"Hook for {f}", "caption": f"Hook for {f}\n\nBody copy.",
                    "hashtags": ["#Filmmaking", "BTS", "lighting setup"], "call_to_action": "DM us",
                    "slides": [{"headline": f"Slide {i}", "body": "b", "image_prompt": f"prompt {i}"}
                               for i in range(1, 4)] if f == "instagram_carousel" else [],
                    "image_prompt": "A gaffer adjusting a softbox" if f in ("instagram_single", "linkedin_post") else "",
                    "video_script": {"title": "Three-person shoot", "duration_seconds": 30,
                                     "scenes": [{"timestamp": "0-3s", "visual": "Wide", "voiceover": "VO",
                                                 "on_screen_text": "3 people"}],
                                     "video_prompt": "b-roll", "shot_list": ["Wide"]}
                    if f in ("instagram_reel", "youtube_short") else
                    {"title": "", "duration_seconds": 0, "scenes": [], "video_prompt": "", "shot_list": []},
                })
            return {"topic": TOPIC, "angle": "Lean crews", "posts": posts}
        if "posts" in props:  # analytics topic classification
            codes = [p["shortcode"] for p in json.loads(prompt.split("<posts>")[1].split("</posts>")[0])]
            return {"posts": [{"shortcode": c, "topic": "ai_video_tools"} for c in codes]}
        raise AssertionError(f"unexpected schema {sorted(props)}")
