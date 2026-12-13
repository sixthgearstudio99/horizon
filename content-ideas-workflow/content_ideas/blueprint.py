"""Stage 3b: Notion Production Blueprints.

For each idea that has had its posts generated, Claude writes a complete
production blueprint (script, shot list, lighting/audio, editing guidelines,
AI-video prompts, kit, schedule, distribution). It becomes a Notion page in the
"Production Blueprints" database, and the page URL is saved back to the idea in
"Ideas & Trends", to its Content Queue posts, and to the original Ideas form row.

Notion API 2025-09-03 (via the official notion-client SDK): a database holds
one or more data sources; pages are created with parent {"type": "data_source_id"}.
If NOTION_PARENT_PAGE_ID is a plain page instead, blueprints become sub-pages of it.
"""

from __future__ import annotations

import logging
from typing import Any, Iterable

from .airtable import Airtable, formula_str
from .config import ConfigError, Settings
from .llm import Claude
from .prompts import a_kind, brand_brief

log = logging.getLogger(__name__)

TEXT_LIMIT = 2000   # Notion rich_text content limit per object
CHILDREN_LIMIT = 100  # blocks per create/append request

_S = {"type": "string"}
_SL = {"type": "array", "items": _S}


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


BLUEPRINT_SCHEMA: dict[str, Any] = _obj({
    "title": _S,
    "logline": _S,
    "objective": _S,
    "target_audience": _S,
    "key_message": _S,
    "format_and_runtime": _S,
    "deliverables": _SL,
    "creative_direction": _obj({"tone": _S, "visual_style": _S, "colour_palette": _S, "music": _S,
                                "references": _SL}),
    "script": {"type": "array", "items": _obj({
        "scene": {"type": "integer"}, "title": _S, "duration": _S, "location": _S,
        "visual": _S, "audio_vo": _S, "on_screen_text": _S})},
    "shot_list": {"type": "array", "items": _obj({
        "shot_id": _S, "scene": {"type": "integer"}, "shot_type": _S, "framing": _S, "lens": _S,
        "movement": _S, "kit": _S, "notes": _S})},
    "lighting_and_audio": _SL,
    "editing_guidelines": _obj({
        "structure_and_pacing": _S, "colour_grade": _S, "sound_design": _S, "captions_and_graphics": _S,
        "transitions": _S, "aspect_ratio_versions": _SL, "export_specs": _SL}),
    "ai_video_prompts": {"type": "array", "items": _obj({"for_shot": _S, "tool": _S, "prompt": _S})},
    "crew_and_kit": _SL,
    "schedule": _SL,
    "distribution": {"type": "array", "items": _obj({"platform": _S, "asset": _S, "notes": _S})},
    "call_to_action": _S,
    "risks_and_mitigations": _SL,
})


def blueprint_system(settings: Settings) -> str:
    name = settings.business.get("name", "the brand")
    return f"""You are the creative producer for {name}, {a_kind(settings)}. You write content \
production blueprints that a one- or two-person team can pick up and shoot from with no further meetings, \
usually with a phone, natural light and the products themselves (e.g. a print being unboxed, hung on a \
wall, styled in a room, compared with the real car).

{brand_brief(settings)}

Rules:
- British English. Practical, specific, achievable in a few hours unless the idea needs more.
- script: every scene in order with duration, location, exactly what is seen, the voiceover/dialogue, on-screen text.
- shot_list: every shot needed for the script, numbered like 1A, 1B, 2A, with shot type, framing, lens \
(phone main/wide/telephoto is fine), movement (static, handheld push-in, gimbal) and kit.
- editing_guidelines: concrete instructions (cut rhythm, grade look in the brand palette, music style and BPM \
range, caption style, safe zones for 9:16, which versions to export).
- ai_video_prompts: text-to-video prompts only where AI b-roll genuinely helps, naming the shot; never \
footage that imitates a real car maker's advert or shows its logos.
- distribution: how the footage becomes each platform asset (Instagram Reel, TikTok, carousel, TikTok photo \
slideshow, newsletter), each pointing to the store.
- Never invent statistics, reviews or customer stories."""


def blueprint_prompt(idea: dict[str, Any], posts: list[dict[str, Any]]) -> str:
    post_lines = []
    for p in posts:
        f = p["fields"]
        post_lines.append(f"- {f.get('Format')}: hook \"{f.get('Hook', '')}\"")
        if f.get("Video Script"):
            post_lines.append("  script draft:\n    " + f["Video Script"].replace("\n", "\n    ")[:1500])
    return f"""Write the production blueprint for this idea.

<idea>
Title: {idea.get('Title', '')}
Summary: {idea.get('Key Summary', '')}
Angle: {idea.get('Content Angle', '')}
Topic: {idea.get('Topic', '')}
Team brief: {idea.get('Description', '')}
Source: {idea.get('Source URL', '')}
</idea>

<posts_already_written>
{chr(10).join(post_lines) or 'none'}
</posts_already_written>

The blueprint must produce footage for all of the posts above, with the long-form or hero piece as the spine."""


# ------------------------------------------------------------------ block builders
def _rt(text: Any, bold: bool = False) -> list[dict[str, Any]]:
    text = str(text or "")
    chunks = [text[i:i + TEXT_LIMIT] for i in range(0, len(text), TEXT_LIMIT)] or [""]
    return [{"type": "text", "text": {"content": c}, "annotations": {"bold": bold}} for c in chunks]


def _block(kind: str, text: Any = "", **extra: Any) -> dict[str, Any]:
    return {"object": "block", "type": kind, kind: {"rich_text": _rt(text), **extra}}


def h2(text: str) -> dict: return _block("heading_2", text)
def h3(text: str) -> dict: return _block("heading_3", text)
def para(text: str) -> dict: return _block("paragraph", text)
def bullet(text: str) -> dict: return _block("bulleted_list_item", text)
def todo(text: str) -> dict: return _block("to_do", text, checked=False)
def divider() -> dict: return {"object": "block", "type": "divider", "divider": {}}


def callout(text: str, emoji: str = "🎬") -> dict:
    return _block("callout", text, icon={"type": "emoji", "emoji": emoji})


def labelled(label: str, text: str) -> dict:
    return {"object": "block", "type": "paragraph",
            "paragraph": {"rich_text": _rt(f"{label}: ", bold=True) + _rt(text)}}


def table(header: list[str], rows: Iterable[list[Any]]) -> dict:
    def row(cells: list[Any]) -> dict:
        return {"object": "block", "type": "table_row", "table_row": {"cells": [_rt(c) for c in cells]}}
    return {"object": "block", "type": "table",
            "table": {"table_width": len(header), "has_column_header": True, "has_row_header": False,
                      "children": [row(header)] + [row(r) for r in rows]}}


def build_blocks(bp: dict[str, Any], idea: dict[str, Any], record_url: str) -> list[dict[str, Any]]:
    cd, eg = bp["creative_direction"], bp["editing_guidelines"]
    blocks: list[dict[str, Any]] = [
        callout(bp["logline"]),
        labelled("Objective", bp["objective"]),
        labelled("Audience", bp["target_audience"]),
        labelled("Key message", bp["key_message"]),
        labelled("Format & runtime", bp["format_and_runtime"]),
        labelled("Call to action", bp["call_to_action"]),
        labelled("Source idea", f"{idea.get('Title', '')} ({record_url})"),
        h2("Deliverables"), *[todo(d) for d in bp["deliverables"]],
        divider(),
        h2("Creative direction"),
        labelled("Tone", cd["tone"]), labelled("Visual style", cd["visual_style"]),
        labelled("Colour palette", cd["colour_palette"]), labelled("Music", cd["music"]),
        *[bullet(f"Reference: {r}") for r in cd["references"]],
        divider(),
        h2("Script"),
    ]
    rows = [s for s in bp["script"]]
    for start in range(0, len(rows), 90):  # keep each table under the 100-children limit
        blocks.append(table(["#", "Scene", "Time", "Location", "Visual", "Audio / VO", "On-screen text"],
                            [[s["scene"], s["title"], s["duration"], s["location"], s["visual"], s["audio_vo"],
                              s["on_screen_text"]] for s in rows[start:start + 90]]))
    blocks += [h2("Shot list")]
    shots = bp["shot_list"]
    for start in range(0, len(shots), 90):
        blocks.append(table(["Shot", "Scene", "Type", "Framing", "Lens", "Movement", "Kit", "Notes"],
                            [[s["shot_id"], s["scene"], s["shot_type"], s["framing"], s["lens"], s["movement"],
                              s["kit"], s["notes"]] for s in shots[start:start + 90]]))
    blocks += [h3("Shot checklist"), *[todo(f"{s['shot_id']} {s['shot_type']} - {s['framing']}") for s in shots]]
    blocks += [divider(), h2("Lighting & audio"), *[bullet(x) for x in bp["lighting_and_audio"]]]
    blocks += [
        divider(), h2("Editing guidelines"),
        labelled("Structure & pacing", eg["structure_and_pacing"]), labelled("Colour grade", eg["colour_grade"]),
        labelled("Sound design", eg["sound_design"]), labelled("Captions & graphics", eg["captions_and_graphics"]),
        labelled("Transitions", eg["transitions"]),
        h3("Versions to export"), *[todo(v) for v in eg["aspect_ratio_versions"]],
        h3("Export specs"), *[bullet(v) for v in eg["export_specs"]],
    ]
    if bp["ai_video_prompts"]:
        blocks += [divider(), h2("AI video prompts")]
        for p in bp["ai_video_prompts"]:
            blocks += [h3(f"{p['for_shot']} · {p['tool']}"),
                       {"object": "block", "type": "code",
                        "code": {"rich_text": _rt(p["prompt"]), "language": "plain text"}}]
    blocks += [divider(), h2("Crew & kit"), *[todo(x) for x in bp["crew_and_kit"]],
               h2("Schedule"), *[bullet(x) for x in bp["schedule"]],
               h2("Distribution plan"),
               table(["Platform", "Asset", "Notes"], [[d["platform"], d["asset"], d["notes"]] for d in bp["distribution"]]),
               h2("Risks & mitigations"), *[bullet(x) for x in bp["risks_and_mitigations"]]]
    return blocks


# ------------------------------------------------------------------ Notion client
class NotionBlueprints:
    """Creates blueprint pages under a database (preferred) or a plain parent page."""

    def __init__(self, settings: Settings, client: Any = None):
        self.settings = settings
        self.cfg = settings.section("notion")
        if client is None:
            from notion_client import Client
            client = Client(auth=settings.require_env("NOTION_API_KEY"), timeout_ms=60_000)
        self.client = client
        self.parent_id = settings.require_env("NOTION_PARENT_PAGE_ID")
        self._parent: dict[str, Any] | None = None
        self._props: dict[str, dict[str, Any]] = {}

    def _resolve_parent(self) -> dict[str, Any]:
        if self._parent is not None:
            return self._parent
        from notion_client import APIResponseError
        try:
            db = self.client.databases.retrieve(database_id=self.parent_id)
            sources = db.get("data_sources") or []
            if not sources:
                raise ConfigError("The Notion database has no data source")
            ds_id = sources[0]["id"]
            self._props = self.client.data_sources.retrieve(data_source_id=ds_id).get("properties", {})
            self._parent = {"type": "data_source_id", "data_source_id": ds_id}
        except APIResponseError as exc:
            if getattr(exc, "status", None) not in (400, 404):
                raise
            log.info("NOTION_PARENT_PAGE_ID is not a database; creating blueprints as sub-pages")
            self._props = {"title": {"type": "title"}}
            self._parent = {"type": "page_id", "page_id": self.parent_id}
        return self._parent

    def _properties(self, bp: dict[str, Any], idea: dict[str, Any], formats: list[str],
                    record_id: str) -> dict[str, Any]:
        """Fill whichever of our properties exist in the database, with matching types."""
        wanted: dict[str, Any] = {
            self.cfg.get("status_property", "Status"): self.cfg.get("initial_status", "Pre-production"),
            "Score": idea.get("Score"),
            "Topic": idea.get("Topic"),
            "Formats": formats,
            "Source URL": idea.get("Source URL") if str(idea.get("Source URL", "")).startswith("http") else None,
            "Source Type": idea.get("Source Type"),
            "Airtable Record ID": record_id,
            "Logline": bp["logline"],
        }
        props: dict[str, Any] = {}
        for name, schema in self._props.items():
            kind = schema.get("type")
            if kind == "title":
                props[name] = {"title": _rt(bp["title"])}
                continue
            value = wanted.get(name)
            if value in (None, "", []):
                continue
            if kind == "select":
                props[name] = {"select": {"name": str(value)[:100]}}
            elif kind == "status":
                props[name] = {"status": {"name": str(value)}}
            elif kind == "multi_select":
                values = value if isinstance(value, list) else [value]
                props[name] = {"multi_select": [{"name": str(v)[:100]} for v in values]}
            elif kind == "number":
                try:
                    props[name] = {"number": float(value)}
                except (TypeError, ValueError):
                    pass
            elif kind == "url":
                props[name] = {"url": str(value)}
            elif kind == "rich_text":
                props[name] = {"rich_text": _rt(value)}
        return props

    def create_page(self, bp: dict[str, Any], idea: dict[str, Any], formats: list[str], record_id: str,
                    record_url: str) -> str:
        parent = self._resolve_parent()
        blocks = build_blocks(bp, idea, record_url)
        page = self.client.pages.create(
            parent=parent,
            properties=self._properties(bp, idea, formats, record_id),
            icon={"type": "emoji", "emoji": self.cfg.get("icon", "🎬")},
            children=blocks[:CHILDREN_LIMIT],
        )
        for start in range(CHILDREN_LIMIT, len(blocks), CHILDREN_LIMIT):
            self.client.blocks.children.append(block_id=page["id"], children=blocks[start:start + CHILDREN_LIMIT])
        return page.get("url") or f"https://www.notion.so/{page['id'].replace('-', '')}"


def generate_blueprints(settings: Settings, claude: Claude, *, trend_record_id: str | None = None,
                        at: Airtable | None = None, notion: NotionBlueprints | None = None) -> dict[str, Any]:
    """Create blueprints for one idea, or every Generated idea that doesn't have one yet."""
    notion = notion or NotionBlueprints(settings)  # fail fast on missing Notion keys
    at = at or settings.airtable()
    trends_t, queue_t, ideas_t = settings.table("trends"), settings.table("content"), settings.table("ideas")
    if trend_record_id:
        ideas = [at.get(trends_t, trend_record_id)]
    else:
        ideas = at.list(trends_t, formula="AND({Status}='Generated', {Notion Blueprint URL}='')",
                        max_records=int(settings.section("notion").get("max_per_run", 5)))
    base_id = settings.env("AIRTABLE_BASE_ID") or ""
    summary: dict[str, Any] = {"blueprints": 0, "urls": [], "failed": []}
    for rec in ideas:
        rid, idea = rec["id"], rec["fields"]
        try:
            posts = at.list(queue_t, formula=f"{{Trend Record ID}}={formula_str(rid)}")
            bp = claude.json_call(system=blueprint_system(settings), prompt=blueprint_prompt(idea, posts),
                                  schema=BLUEPRINT_SCHEMA,
                                  effort=settings.section("claude").get("blueprint_effort", "high"))
            formats = sorted({p["fields"].get("Format") for p in posts if p["fields"].get("Format")})
            record_url = f"https://airtable.com/{base_id}/{rid}" if base_id else rid
            url = notion.create_page(bp, idea, formats, rid, record_url)
            at.update(trends_t, rid, {"Notion Blueprint URL": url})
            if posts:
                at.update_many(queue_t, [(p["id"], {"Notion Blueprint URL": url}) for p in posts])
            if idea.get("Idea Record ID"):
                at.update(ideas_t, idea["Idea Record ID"], {"Notion Blueprint URL": url})
            summary["blueprints"] += 1
            summary["urls"].append(url)
            log.info("Notion blueprint for %s: %s", rid, url)
        except ConfigError:
            raise
        except Exception as exc:
            log.exception("Blueprint failed for %s", rid)
            at.update(trends_t, rid, {"Error": f"Notion blueprint: {exc}"[:1000]})
            summary["failed"].append(rid)
    return summary
