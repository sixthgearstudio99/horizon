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
        """Evaluates the subset of Airtable formulas the code uses: AND/OR of {X}='v' / {X}!='v'."""
        if not formula:
            return True
        formula = formula.strip()
        fn = re.fullmatch(r"(AND|OR)\((.*)\)", formula, re.S)
        if fn:
            parts, depth, cur = [], 0, ""
            for ch in fn.group(2):
                if ch == "," and depth == 0:
                    parts.append(cur)
                    cur = ""
                    continue
                depth += (ch == "(") - (ch == ")")
                cur += ch
            parts.append(cur)
            results = [self._match(fields, part) for part in parts]
            return all(results) if fn.group(1) == "AND" else any(results)
        bare = re.fullmatch(r"\{(.+?)\}", formula)  # a bare field: true when it has a value
        if bare:
            return bool(fields.get(bare.group(1)))
        m = re.fullmatch(r"\{(.+?)\}\s*(=|!=)\s*'(.*)'", formula)
        assert m, f"unsupported formula in fake: {formula}"
        name, op, value = m.groups()
        actual = fields.get(name) or ""
        return (actual == value) if op == "=" else (actual != value)

    def list(self, table, formula=None, max_records=None, sort=None):
        rows = [{"id": rid, "fields": dict(f)} for rid, f in self._t(table).items() if self._match(f, formula)]
        for field, direction in reversed(sort or []):
            rows.sort(key=lambda r: (isinstance(r["fields"].get(field), str), r["fields"].get(field) or 0),
                      reverse=direction == "desc")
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
        # Like Airtable, {"id": ...} keeps an uploaded attachment as it is (url, filename and all).
        known = {a["id"]: a for a in getattr(self, "uploaded_attachments", [])}
        fields = {k: [known.get(a.get("id"), a) if isinstance(a, dict) else a for a in v]
                  if isinstance(v, list) else v for k, v in fields.items()}
        self._t(table)[record_id].update({k: v for k, v in fields.items() if v is not None})
        return {"id": record_id, "fields": dict(self._t(table)[record_id])}

    def upload_attachment(self, record_id, field, data, filename, content_type):
        self.uploads = getattr(self, "uploads", [])
        self.uploads.append((record_id, field, filename, content_type, data))
        att = {"id": f"att{len(self.uploads)}", "url": f"https://v5.airtableusercontent.com/{filename}",
               "filename": filename, "type": content_type, "size": len(data)}
        self.uploaded_attachments = getattr(self, "uploaded_attachments", []) + [att]
        for table in self.tables.values():
            if record_id in table:
                table[record_id].setdefault(field, []).append(att)
        return att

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


TOPIC = "behind_the_print"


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
            enum = props["concepts"]["items"]["properties"]["format"]["enum"]
            fmt = (enum * 5)[:5]
            return {
                "week_headline": "AI-assisted lean shoots are winning",
                "executive_summary": "Lean crews + AI edit tools dominate attention this week.",
                "youtube_insights": ["BTS breakdowns of lean shoots outperform."],
                "social_insights": ["Lineage carousels drive saves."],
                "concepts": [{
                    "format": f, "working_title": f"Concept {n} <b>&</b>", "platforms": ["LinkedIn"],
                    "hook": "We shot this with three people.", "concept": "A concept.",
                    "outline": ["Beat 1", "Beat 2"], "why_now": "Because.", "production_notes": "One FX3.",
                    "call_to_action": "Book a call.", "effort": "low", "inspired_by": ["https://example.com/a"],
                } for n, f in enumerate(fmt, 1)],
            }
        if "angle" in props:  # copy package
            post_props = props["posts"]["items"]["properties"]
            formats = post_props["format"]["enum"]
            handles = [h for h in post_props["product_handles"]["items"]["enum"] if h]
            self.catalogue_handles = handles
            posts = []
            for f in formats:
                posts.append({
                    "format": f, "hook_structure": "Contrarian take", "hook": f"Hook for {f}",
                    "caption": f"Hook for {f}\n\nBody copy.",
                    "thread": [f"Tweet {i} about lean crews." for i in range(1, 4)] if f == "twitter_thread" else [],
                    "hashtags": ["#Porsche911", "aircooled", "car art", "#automotiveart"], "call_to_action": "Link in bio",
                    "product_handles": handles[:2],
                    # slide 1 shows the first product (if any); the rest are AI images
                    "slides": [{"headline": f"Slide {i}", "body": "b",
                                "product_handle": handles[0] if handles and i == 1 else "",
                                "image_prompt": "" if handles and i == 1 else f"prompt {i}"}
                               for i in range(1, 4)] if f in ("instagram_carousel", "tiktok_slideshow") else [],
                    "image_product_handle": handles[0] if handles and f == "instagram_single" else "",
                    "image_prompt": "A 993 on a wet B-road at dusk" if f in ("instagram_single", "linkedin_post") else "",
                    "video_script": {"title": "Three-person shoot", "duration_seconds": 30,
                                     "scenes": [{"timestamp": f"{i * 3}-{i * 3 + 3}s", "seconds": 3,
                                                 "visual": "Wide", "voiceover": "",
                                                 "on_screen_text": f"Scene {i} text",
                                                 "product_handle": handles[0] if handles and i in (0, 3) else "",
                                                 "image_prompt": "" if handles and i in (0, 3) else "a 993 at dawn"}
                                                for i in range(4)],
                                     "video_prompt": "b-roll", "shot_list": ["Wide"]}
                    if f in ("instagram_reel", "tiktok_video", "youtube_short", "youtube_long") else
                    {"title": "", "duration_seconds": 0, "scenes": [], "video_prompt": "", "shot_list": []},
                })
            return {"topic": TOPIC, "angle": "Lean crews", "posts": posts}
        if "posts" in props:  # analytics topic classification
            refs = [p["ref"] for p in json.loads(prompt.split("<posts>")[1].split("</posts>")[0])]
            return {"posts": [{"ref": r, "topic": "car_culture_and_scene"} for r in refs]}
        if "logline" in props:  # Notion production blueprint
            return blueprint_fixture()
        raise AssertionError(f"unexpected schema {sorted(props)}")


def blueprint_fixture() -> dict:
    return {
        "title": "Three-Person Shoot", "logline": "How a lean crew shot a national ad.",
        "objective": "Win inbound briefs.", "target_audience": "UK marketing heads",
        "key_message": "Lean is not cheap.", "format_and_runtime": "60s Reel + 8 min YouTube",
        "deliverables": ["9:16 Reel", "16:9 YouTube"],
        "creative_direction": {"tone": "Candid", "visual_style": "Handheld", "colour_palette": "Charcoal/orange",
                               "music": "Lo-fi", "references": ["https://example.com/ref"]},
        "script": [{"scene": n, "title": f"Scene {n}", "duration": "5s", "location": "Studio",
                    "visual": "Wide", "audio_vo": "VO " * 900, "on_screen_text": "3 people"} for n in (1, 2)],
        "shot_list": [{"shot_id": f"1{c}", "scene": 1, "shot_type": "Wide", "framing": "WS", "lens": "24mm",
                       "movement": "Static", "kit": "FX3", "notes": ""} for c in "ABCDEFGHIJ" * 12],
        "lighting_and_audio": "Key + fill; lav.",
        "editing_guidelines": {"structure_and_pacing": "Fast", "colour_grade": "Warm", "sound_design": "Risers",
                               "captions_and_graphics": "Burnt-in", "transitions": "Hard cuts",
                               "aspect_ratio_versions": "9:16, 16:9", "export_specs": "H.264 4K"},
        "ai_video_prompts": [{"for_shot": "1A", "tool": "Veo", "prompt": "Cinematic wide of a studio"}],
        "crew_and_kit": "3 crew; FX3", "schedule": "Half day", "risks_and_mitigations": "Backup batteries",
        "distribution": [{"platform": "Instagram", "asset": "Reel", "notes": "Post Tue"}],
        "call_to_action": "Book a call",
    }


class FakeNotion:
    """Mimics notion_client.Client (2025-09-03 API: databases have data sources)."""

    def __init__(self, is_database=True):
        self.created, self.appended = [], []
        outer = self

        class Databases:
            def retrieve(self, database_id):
                if not is_database:
                    raise _api_error(404)
                return {"id": database_id, "data_sources": [{"id": "ds-1", "name": "Production Blueprints"}]}

        class DataSources:
            def retrieve(self, data_source_id):
                return {"id": data_source_id, "properties": {
                    "Name": {"type": "title"}, "Status": {"type": "status"}, "Score": {"type": "number"},
                    "Formats": {"type": "multi_select"}, "Airtable Record ID": {"type": "rich_text"},
                    "Source URL": {"type": "url"}, "Topic": {"type": "select"}}}

        class Pages:
            def create(self, **kwargs):
                outer.created.append(kwargs)
                pid = f"page-{len(outer.created)}"
                return {"id": pid, "url": f"https://www.notion.so/{pid}"}

        class Children:
            def append(self, block_id, children):
                outer.appended.append((block_id, children))
                return {}

        class Blocks:
            children = Children()

        self.databases, self.data_sources, self.pages, self.blocks = Databases(), DataSources(), Pages(), Blocks()


def _api_error(status):
    import httpx
    from notion_client import APIResponseError
    return APIResponseError("object_not_found", status, "not a database", httpx.Headers(), "{}")
