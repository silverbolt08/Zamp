"""Run submission, staff-facing run read APIs and the staff decision."""
import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from neo4j.exceptions import DriverError, Neo4jError
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, field_validator
from sse_starlette.sse import EventSourceResponse

from vte.db import repo
from vte.events import bus
from vte.graphdb.client import graph_dataset
from vte.graphdb.queries import subgraph
from vte.identity import vendor_key
from vte.models import RunDetail, RunStatus, RunSummary
from vte.routes.uploads import UPLOAD_ROUTE_LIMITS, Upload, read_uploads
from vte.workflow import runner

log = logging.getLogger(__name__)
router = APIRouter()
GRAPH_TIMEOUT_S = 10


def pool_or_503(request: Request) -> AsyncConnectionPool:
    pool = request.app.state.pool
    if pool is None or not runner.is_ready():
        raise HTTPException(503, "Database unavailable; try again shortly.")
    return pool


async def create_and_start(
    pool: AsyncConnectionPool,
    submission: dict,
    uploads: list[Upload],
    scenario_id: str | None = None,
    as_of: str | None = None,
    dataset: str = "demo",
) -> UUID:
    """Store the run and its documents in one transaction, then schedule the workflow."""
    async with pool.connection() as conn, conn.transaction():
        run_id = await repo.create_run(conn, dataset, scenario_id, submission,
                                       vendor_key=vendor_key(submission))
        for u in uploads:
            await repo.add_document(conn, run_id, u.filename, u.mime, u.content,
                                    source="submission", attempt=1)
    await runner.start_run(run_id, as_of=as_of)
    return run_id


@router.post("/runs", status_code=202, **UPLOAD_ROUTE_LIMITS)
async def submit_run(
    request: Request,
    submission: Annotated[str, Form()],
    files: Annotated[list[UploadFile], File()],
) -> dict[str, str]:
    pool = pool_or_503(request)
    try:
        sub = json.loads(submission)
    except json.JSONDecodeError:
        raise HTTPException(422, "Field 'submission' must be a JSON object.") from None
    if not isinstance(sub, dict):
        raise HTTPException(422, "Field 'submission' must be a JSON object.")
    sub.pop("documents", None)
    uploads = await read_uploads(files)
    run_id = await create_and_start(pool, sub, uploads)
    return {"run_id": str(run_id)}


@router.get("/runs", response_model=list[RunSummary])
async def list_runs(
    request: Request, status: RunStatus | None = None, q: str | None = None,
    dataset: Literal["demo", "eval"] | None = None,
) -> list[RunSummary]:
    async with pool_or_503(request).connection() as conn:
        return await repo.list_runs(conn, status=status, q=q, dataset=dataset)


NOT_RERUNNABLE = "Only an interrupted or failed run can be re-run."


@router.post("/runs/{run_id}/rerun", status_code=202)
async def rerun_run(request: Request, run_id: UUID) -> dict[str, str]:
    """Run an INTERRUPTED or ERROR run again from the start (same run, same documents)."""
    pool = pool_or_503(request)
    async with pool.connection() as conn:
        if not await repo.run_exists(conn, run_id):
            raise HTTPException(404, "Run not found.")
        if runner.is_active(run_id) or not await repo.claim_for_rerun(conn, run_id):
            raise HTTPException(409, NOT_RERUNNABLE)
    await runner.rerun(run_id)
    return {"status": "rerunning"}


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(request: Request, run_id: UUID) -> RunDetail:
    async with pool_or_503(request).connection() as conn:
        try:
            return await repo.get_run_detail(conn, run_id)
        except LookupError:
            raise HTTPException(404, "Run not found.") from None


@router.get("/runs/{run_id}/graph")
async def get_run_graph(request: Request, run_id: UUID) -> dict:
    """The run's vendor, its identifiers and the vendors sharing them (1 hop), with paths."""
    pool = pool_or_503(request)
    driver = getattr(request.app.state, "driver", None)
    if driver is None:
        raise HTTPException(503, "The vendor graph (Neo4j) is not available.")
    async with pool.connection() as conn:
        run = await repo.get_run(conn, run_id)
    if run is None:
        raise HTTPException(404, "Run not found.")
    key = vendor_key(run["submission"])
    if key is None:
        return {"nodes": [], "edges": [], "paths": []}
    try:
        async with asyncio.timeout(GRAPH_TIMEOUT_S):
            return await subgraph(driver, graph_dataset(run["dataset"]), key)
    except (Neo4jError, DriverError, OSError, TimeoutError):
        log.exception("reading the vendor graph for run %s failed", run_id)
        raise HTTPException(503, "The vendor graph (Neo4j) is not available.") from None


NOTE_MAX_CHARS = 2000
ACTOR_MAX_CHARS = 100
NOT_WAITING_FOR_STAFF = "This run is not waiting for a staff decision."
# Zero-width and bidi controls: invisible, and can make a note read differently than stored.
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_RAW_CAP = 10  # reject absurd input before cleaning it: 10x the limit
_LINE_BREAKS = re.compile(r"[\r\n\u0085\u2028\u2029]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_CONTROL_BUT_LINES = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # keeps \t and \n


class StaffDecisionIn(BaseModel):
    """Staff Approve / Reject of a run waiting for staff review. There is no staff login:
    `actor` is the name staff type in (self-declared)."""
    decision: Literal["APPROVED", "REJECTED"]
    note: str
    actor: str

    @field_validator("note")
    @classmethod
    def _note(cls, v: str) -> str:
        if len(v) > NOTE_MAX_CHARS * _RAW_CAP:
            raise ValueError(f"The note must be at most {NOTE_MAX_CHARS} characters.")
        v = _INVISIBLE.sub("", v)
        v = _CONTROL_BUT_LINES.sub("", v.replace("\r\n", "\n").replace("\r", "\n"))
        v = v.strip()
        if not v:
            raise ValueError("A note is required.")
        if len(v) > NOTE_MAX_CHARS:
            raise ValueError(f"The note must be at most {NOTE_MAX_CHARS} characters.")
        return v

    @field_validator("actor")
    @classmethod
    def _actor(cls, v: str) -> str:
        if len(v) > ACTOR_MAX_CHARS * _RAW_CAP:
            raise ValueError(f"The name must be at most {ACTOR_MAX_CHARS} characters.")
        v = _INVISIBLE.sub("", v)
        if _LINE_BREAKS.search(v):
            raise ValueError("The name must be one line.")
        v = _CONTROL.sub("", v).strip()
        if not v:
            raise ValueError("Your name is required.")
        if len(v) > ACTOR_MAX_CHARS:
            raise ValueError(f"The name must be at most {ACTOR_MAX_CHARS} characters.")
        return v


@router.post("/runs/{run_id}/staff-decision", status_code=202)
async def staff_decision(request: Request, run_id: UUID, body: StaffDecisionIn) -> dict:
    """Approve or reject a run waiting for staff review (PENDING_STAFF only; 409 otherwise).
    The database decides who acts: one conditional UPDATE moves the run to RUNNING and stores
    the human decision, so of two concurrent decisions exactly one wins. The rule decision
    stays as it is. 202 once the same run's resume is scheduled; it ends APPROVED/REJECTED."""
    pool = pool_or_503(request)
    human = {"decision": body.decision, "note": body.note, "actor": body.actor,
             "at": datetime.now(UTC).isoformat()}
    async with pool.connection() as conn, conn.transaction():
        if not await repo.claim_for_staff(conn, run_id, human):
            if not await repo.run_exists(conn, run_id):
                raise HTTPException(404, "Run not found.")
            raise HTTPException(409, NOT_WAITING_FOR_STAFF)
    log.info("staff decision %s stored for run %s", body.decision, run_id)
    await runner.resume_staff(run_id, human)
    return {"status": "received"}


def _content_disposition(filename: str) -> str:
    ascii_name = re.sub(r'[^\x20-\x7e]|["\\]', "_", filename) or "document"
    return f"inline; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


@router.get("/runs/{run_id}/documents/{doc_id}")
async def get_document(request: Request, run_id: UUID, doc_id: UUID) -> Response:
    async with pool_or_503(request).connection() as conn:
        doc = await repo.get_document(conn, run_id, doc_id)
    if doc is None:
        raise HTTPException(404, "Document not found in this run.")
    return Response(content=doc.content, media_type=doc.mime,
                    headers={"Content-Disposition": _content_disposition(doc.filename)})


_TERMINAL = {RunStatus.APPROVED, RunStatus.REJECTED, RunStatus.ERROR, RunStatus.INTERRUPTED}
SSE_PING_SECONDS = 15


def _last_event_id(request: Request) -> int:
    """Resume point: the Last-Event-ID header wins over ?after=; anything invalid means 0."""
    for raw in (request.headers.get("last-event-id"), request.query_params.get("after")):
        if raw is not None:
            try:
                return max(int(raw), 0)
            except ValueError:
                return 0
    return 0


def _frame(row: dict) -> dict:
    return {"id": str(row["id"]), "event": row["type"],
            "data": json.dumps(jsonable_encoder(row))}


@router.get("/runs/{run_id}/events")
async def run_events(request: Request, run_id: UUID) -> EventSourceResponse:
    """Server-Sent Events for one run: replay the stored events, then follow live.

    Ordering assumption: run_events.id is a bigserial and each run has exactly one sequential
    workflow task emitting its events, so ids are monotonic per run. Subscribing before the
    replay can deliver an event twice (once from each); "skip any id <= last id sent" removes
    that overlap without losing anything.
    """
    pool = pool_or_503(request)
    async with pool.connection() as conn:
        run = await repo.get_run(conn, run_id)
    if run is None:
        raise HTTPException(404, "Run not found.")
    after = _last_event_id(request)
    key = str(run_id)

    async def stream():
        q = bus.subscribe(key)  # first, so nothing emitted during the replay is missed
        try:
            # Sampled before the replay: if the run is already over, the replay is complete.
            async with pool.connection() as conn:
                row = await repo.get_run(conn, run_id)
            over = (row is not None and row["status"] in {s.value for s in _TERMINAL}
                    and not runner.is_active(key))
            last = after
            # A re-run run has more than one run_finished: replay all of history, then stop
            # only if the run is over now.
            for ev in await bus.replay(key, after):
                last = ev["id"]
                yield _frame(ev)
            if over:
                return
            while True:  # paused runs stay open until the client disconnects
                ev = await q.get()
                if ev["id"] <= last:
                    continue
                last = ev["id"]
                yield _frame(ev)
                if ev["type"] == "run_finished":
                    return
        finally:
            bus.unsubscribe(key, q)

    return EventSourceResponse(
        stream(), ping=SSE_PING_SECONDS,
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
