"""Run submission and staff-facing run read APIs."""
import json
import re
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from psycopg_pool import AsyncConnectionPool

from vte.db import repo
from vte.identity import vendor_key
from vte.models import RunDetail, RunStatus, RunSummary
from vte.workflow import runner

router = APIRouter()

MAX_FILE_BYTES = 10 * 1024 * 1024
_MAGIC = [
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
]


@dataclass
class Upload:
    filename: str
    mime: str
    content: bytes


def sniff_mime(content: bytes) -> str | None:
    """Mime from magic bytes; None if not a PDF, PNG or JPEG. The client's type is ignored."""
    return next((mime for magic, mime in _MAGIC if content.startswith(magic)), None)


def validate_upload(filename: str, content: bytes) -> Upload:
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(422, f"File '{filename}' is larger than 10 MB.")
    mime = sniff_mime(content)
    if mime is None:
        raise HTTPException(422, f"File '{filename}' is not a PDF, PNG or JPEG.")
    return Upload(filename, mime, content)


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


async def _read_capped(file: UploadFile) -> bytes:
    return await file.read(MAX_FILE_BYTES + 1)  # one byte over is enough to reject


@router.post("/runs", status_code=202)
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
    uploads = [validate_upload(f.filename or "upload", await _read_capped(f)) for f in files]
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
