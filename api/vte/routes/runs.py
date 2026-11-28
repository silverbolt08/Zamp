"""Run submission and staff-facing run read APIs."""
import asyncio
import json
import logging
import re
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from neo4j.exceptions import DriverError, Neo4jError
from psycopg_pool import AsyncConnectionPool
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
) -> UUID:
    """Store the run and its documents in one transaction, then schedule the workflow."""
    async with pool.connection() as conn, conn.transaction():
        run_id = await repo.create_run(conn, "demo", scenario_id, submission,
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
    request: Request, status: RunStatus | None = None, q: str | None = None
) -> list[RunSummary]:
    async with pool_or_503(request).connection() as conn:
        return await repo.list_runs(conn, status=status, q=q)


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
            for ev in await bus.replay(key, after):
                last = ev["id"]
                yield _frame(ev)
                if ev["type"] == "run_finished":
                    return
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
