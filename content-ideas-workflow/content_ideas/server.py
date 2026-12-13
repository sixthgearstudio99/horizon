"""Webhook server (FastAPI) so n8n, Airtable automations, Make, Zapier or cron can drive each stage.

POST /webhooks/run_daily                  Stage 1-2  {"sources": ["youtube","tavily"]}       (all optional)
POST /webhooks/ingest_ideas               Stage 1-2  {}  team ideas from the Airtable "Ideas" form only
POST /webhooks/create_post                Stage 3    {"trend_record_id": "rec...", "formats": [...]}
POST /webhooks/generate_notion_blueprint  Stage 3    {"trend_record_id": "rec..."}
POST /webhooks/generate_media             Stage 4    {"content_record_id": "rec..."}
POST /webhooks/publish_content            Stage 5    {"content_record_id": "rec..."}  (ready_to_post = POST_NOW)
POST /webhooks/weekly_digest              Stage 5    {"send_email": true}
POST /webhooks/fetch_analytics            Stage 6    {}

`recordId` is accepted as an alias for trend_record_id / content_record_id (handy in Airtable scripts).
GET  /jobs/{job_id}   GET /jobs   GET /health

Every webhook needs the header `X-Webhook-Secret: <WEBHOOK_SECRET>` (or `Authorization: Bearer <secret>`).
Jobs run in the background and return 202 + a job id; add `?wait=true` to block until done (max 5 min).
Each stage has its own single-worker queue, so two publish runs can never overlap.
"""

from __future__ import annotations

import hmac
import logging
import threading
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import pipeline
from .config import Settings, load_settings

log = logging.getLogger("content_ideas.server")

MAX_JOBS = 500
WAIT_SECONDS = 300


class Job(BaseModel):
    id: str
    kind: str
    status: str = "queued"  # queued | running | succeeded | nothing_to_do | failed
    params: dict[str, Any] = {}
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    result: Any = None
    error: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobRunner:
    def __init__(self):
        self.jobs: OrderedDict[str, Job] = OrderedDict()
        self.lock = threading.Lock()
        self.queues: dict[str, ThreadPoolExecutor] = {}

    def submit(self, kind: str, params: dict[str, Any], fn: Callable[[], Any]):
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, params=params, created_at=_now())
        with self.lock:
            self.jobs[job.id] = job
            while len(self.jobs) > MAX_JOBS:
                self.jobs.popitem(last=False)
            queue = self.queues.setdefault(kind, ThreadPoolExecutor(max_workers=1, thread_name_prefix=kind))

        def run():
            job.status, job.started_at = "running", _now()
            log.info("Job %s (%s) started", job.id, kind, extra={"job_id": job.id, "stage": kind})
            try:
                job.result = fn()
                job.status = "succeeded"
            except pipeline.NothingToDo as exc:
                job.status, job.error = "nothing_to_do", str(exc)
            except Exception as exc:
                log.exception("Job %s (%s) failed", job.id, kind, extra={"job_id": job.id, "stage": kind})
                job.status, job.error = "failed", f"{type(exc).__name__}: {exc}"
            finally:
                job.finished_at = _now()
                log.info("Job %s (%s) %s", job.id, kind, job.status, extra={"job_id": job.id, "stage": kind})
            return job

        return job, queue.submit(run)


# ------------------------------------------------------------------ payloads
class _Payload(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class DailyIn(_Payload):
    sources: list[str] | None = None


class CreatePostIn(_Payload):
    trend_record_id: str | None = Field(None, alias="recordId")
    formats: list[str] | None = None
    generate_media: bool | None = None  # default: generation.auto_generate_media
    notion_blueprint: bool | None = None  # default: notion.auto_create


class TrendIn(_Payload):
    trend_record_id: str | None = Field(None, alias="recordId")


class RecordIn(_Payload):
    content_record_id: str | None = Field(None, alias="recordId")


class DigestIn(_Payload):
    send_email: bool = True


def _chain(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except pipeline.NothingToDo as exc:
        return {"skipped": str(exc)}
    except Exception as exc:
        log.exception("Chained stage failed")
        return {"error": f"{type(exc).__name__}: {exc}"}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    secret = settings.env("WEBHOOK_SECRET")
    if not secret:
        raise RuntimeError("WEBHOOK_SECRET is not set; refusing to start an unauthenticated server")
    runner = JobRunner()
    app = FastAPI(title="Sixth Gear Studios Content Machine", version="3.0.0")
    app.state.runner = runner

    def auth(x_webhook_secret: str | None = Header(None), authorization: str | None = Header(None)) -> None:
        supplied = x_webhook_secret or (authorization or "").removeprefix("Bearer ").strip()
        if not supplied or not hmac.compare_digest(supplied, secret):
            raise HTTPException(status_code=401, detail="invalid or missing webhook secret")

    def respond(kind: str, params: dict[str, Any], fn: Callable[[], Any], wait: bool) -> JSONResponse:
        job, future = runner.submit(kind, params, fn)
        if wait:
            try:
                future.result(timeout=WAIT_SECONDS)
            except FutureTimeout:
                pass
            code = 200 if job.status in ("succeeded", "nothing_to_do") else (500 if job.status == "failed" else 202)
            return JSONResponse(job.model_dump(), status_code=code)
        return JSONResponse({"job_id": job.id, "status": job.status, "status_url": f"/jobs/{job.id}"},
                            status_code=202)

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "time": _now()}

    @app.post("/webhooks/run_daily", dependencies=[Depends(auth)])
    def run_daily(body: DailyIn = DailyIn(), wait: bool = Query(False)):
        sources = body.sources or list(pipeline.SOURCES)
        unknown = set(sources) - pipeline.SOURCES.keys()
        if unknown:
            raise HTTPException(422, f"unknown sources: {', '.join(sorted(unknown))}")
        return respond("run_daily", body.model_dump(), lambda: pipeline.run_daily(settings, sources=sources), wait)

    @app.post("/webhooks/create_post", dependencies=[Depends(auth)])
    def create_post(body: CreatePostIn = CreatePostIn(), wait: bool = Query(False)):
        media = body.generate_media
        if media is None:
            media = bool(settings.section("generation").get("auto_generate_media", True))
        notion = body.notion_blueprint
        if notion is None:
            notion = bool(settings.section("notion").get("auto_create", True))

        def work():
            out = pipeline.run_create_posts(settings, trend_record_id=body.trend_record_id, formats=body.formats)
            # Follow-on stages are best effort: copy already exists in Airtable if they fail.
            if notion and out.get("trend_ids"):
                out["notion"] = _chain(lambda: [pipeline.run_blueprints(settings, trend_record_id=t)["urls"]
                                                for t in out["trend_ids"]])
            if media and out.get("posts"):
                out["media"] = _chain(lambda: pipeline.run_generate_media(settings))
            return out
        return respond("create_post", body.model_dump(), work, wait)

    @app.post("/webhooks/generate_notion_blueprint", dependencies=[Depends(auth)])
    def generate_notion_blueprint(body: TrendIn = TrendIn(), wait: bool = Query(False)):
        return respond("generate_notion_blueprint", body.model_dump(),
                       lambda: pipeline.run_blueprints(settings, trend_record_id=body.trend_record_id), wait)

    @app.post("/webhooks/ingest_ideas", dependencies=[Depends(auth)])
    def ingest_ideas(wait: bool = Query(False)):
        # Same queue as run_daily so a form submission can't race the daily scrape.
        return respond("run_daily", {"sources": ["manual"]},
                       lambda: pipeline.run_daily(settings, sources=["manual"]), wait)

    @app.post("/webhooks/generate_media", dependencies=[Depends(auth)])
    def generate_media(body: RecordIn = RecordIn(), wait: bool = Query(False)):
        return respond("generate_media", body.model_dump(),
                       lambda: pipeline.run_generate_media(settings, content_record_id=body.content_record_id), wait)

    @app.post("/webhooks/publish_content", dependencies=[Depends(auth)])
    def publish_content(body: RecordIn = RecordIn(), wait: bool = Query(False)):
        return respond("publish_content", body.model_dump(),
                       lambda: pipeline.run_publish(settings, content_record_id=body.content_record_id), wait)

    @app.post("/webhooks/weekly_digest", dependencies=[Depends(auth)])
    def weekly_digest(body: DigestIn = DigestIn(), wait: bool = Query(False)):
        return respond("weekly_digest", body.model_dump(),
                       lambda: pipeline.run_digest(settings, send_email=body.send_email), wait)

    @app.post("/webhooks/fetch_analytics", dependencies=[Depends(auth)])
    def fetch_analytics(wait: bool = Query(False)):
        return respond("fetch_analytics", {}, lambda: pipeline.run_analytics(settings), wait)

    @app.get("/jobs", dependencies=[Depends(auth)])
    def list_jobs(limit: int = 50):
        return [j.model_dump() for j in list(runner.jobs.values())[-limit:]][::-1]

    @app.get("/jobs/{job_id}", dependencies=[Depends(auth)])
    def get_job(job_id: str):
        job = runner.jobs.get(job_id)
        if not job:
            raise HTTPException(404, "unknown job")
        return job.model_dump()

    return app


def serve(config_path: str | None, host: str, port: int) -> None:
    import uvicorn
    app = create_app(load_settings(config_path))
    log.info("Webhook server listening on %s:%d", host, port)
    uvicorn.run(app, host=host, port=port, log_config=None)
