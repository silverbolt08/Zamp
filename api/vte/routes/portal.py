"""Vendor portal API. Public (the token is the only credential), vendor-safe responses only:
never evidence, check summaries, issue codes, reference values or messages."""
import json
import logging
import re
from pathlib import PurePath
from typing import NoReturn

from fastapi import APIRouter, HTTPException, Request
from starlette.datastructures import UploadFile

from vte import portal
from vte.db import repo
from vte.portal import TokenClosed, TokenUnknown, portal_issues
from vte.routes.runs import pool_or_503
from vte.routes.uploads import (
    MAX_FILE_BYTES,
    UPLOAD_ROUTE_LIMITS,
    Upload,
    check_file_count,
    validate_upload,
)
from vte.workflow import runner

log = logging.getLogger(__name__)
router = APIRouter()

NOTE_MAX_CHARS = 2000
FIELD_VALUE_MAX_CHARS = 200
_FORM_MAX_PARTS = 50  # parser bound; the real file limit (10) is checked with a clear 422
_DOC_KEY = re.compile(r"^doc_(\d{1,4})$")
_EMPTY_MIME = {"application/pdf": "application/pdf", "image/png": "image/png",
               "image/jpeg": "image/jpeg", ".pdf": "application/pdf", ".png": "image/png",
               ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}

NOT_VALID = "This link is not valid."
CLOSED = "This request is closed."
BUSY = "We are still checking your previous reply. Please try again in a few minutes."


def _token_error(exc: Exception) -> NoReturn:
    if isinstance(exc, TokenUnknown):
        raise HTTPException(404, NOT_VALID) from None
    if isinstance(exc, TokenClosed) and exc.busy:
        raise HTTPException(409, BUSY) from None
    raise HTTPException(410, CLOSED) from None


async def _open(request: Request, token: str):
    """(run_id, expires_at, submission, current checks); 404 / 409 / 410 on a bad token."""
    pool = pool_or_503(request)
    async with pool.connection() as conn:
        try:
            tok = await portal.open_token(conn, token)
        except (TokenUnknown, TokenClosed) as exc:
            _token_error(exc)
        run = await repo.get_run(conn, tok.run_id)
        checks = await repo.current_checks(conn, tok.run_id)
    return tok, run["submission"], checks


def _company(sub: dict) -> str | None:
    return sub.get("company_name") or sub.get("legal_name")


@router.get("/portal/{token}")
async def get_portal(request: Request, token: str) -> dict:
    tok, sub, checks = await _open(request, token)
    issues = portal_issues(checks, sub.get("country"))
    return {"company_name": _company(sub), "issues": [i.public() for i in issues],
            "expires_at": tok.expires_at}


def _empty_upload(filename: str, declared: str | None) -> Upload:
    """A 0-byte file has no magic bytes: accept it if its declared type or extension is an
    allowed one; it is stored and the re-check marks it unreadable (DOC_UNREADABLE)."""
    mime = _EMPTY_MIME.get((declared or "").split(";")[0].strip().lower()) or _EMPTY_MIME.get(
        PurePath(filename).suffix.lower())
    if mime is None:
        raise HTTPException(422, f"File '{filename}' is not a PDF, PNG or JPEG.")
    return Upload(filename, mime, b"")


def _parse_fields(raw: object, allowed: set[str]) -> dict[str, str]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}
    if not isinstance(raw, str):
        raise HTTPException(422, "Field 'fields' must be a JSON object.")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(422, "Field 'fields' must be a JSON object.") from None
    if not isinstance(data, dict):
        raise HTTPException(422, "Field 'fields' must be a JSON object.")
    out: dict[str, str] = {}
    for name, value in data.items():
        if name not in allowed:
            raise HTTPException(422, f"Field '{name}' is not one of the requested fields.")
        if not isinstance(value, str) or not value.strip() or len(
                value.strip()) > FIELD_VALUE_MAX_CHARS:
            raise HTTPException(422, f"Field '{name}' must be a non-empty text of at most "
                                     f"{FIELD_VALUE_MAX_CHARS} characters.")
        out[name] = value.strip()
    return out


def _parse_note(raw: object) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise HTTPException(422, "Field 'note' must be text.")
    note = raw.strip()
    if len(note) > NOTE_MAX_CHARS:
        raise HTTPException(422, f"The note must be at most {NOTE_MAX_CHARS} characters.")
    return note or None


@router.post("/portal/{token}/reply", status_code=202, **UPLOAD_ROUTE_LIMITS)
async def post_reply(request: Request, token: str) -> dict:
    """multipart: `fields` (JSON {field: new value}, only fields the issues ask for), `note`
    (<= 2000 chars), files `doc_<index>` (one per document issue; same type and size rules as
    POST /api/runs). 202 once stored and the re-check is scheduled."""
    tok, sub, checks = await _open(request, token)
    run_id = tok.run_id
    issues = portal_issues(checks, sub.get("country"))
    doc_slots = {i.index: i for i in issues if i.kind == "document"}
    allowed_fields = {i.field for i in issues if i.kind == "field"}

    form = await request.form(max_files=_FORM_MAX_PARTS, max_fields=_FORM_MAX_PARTS)
    try:
        fields = _parse_fields(form.get("fields"), allowed_fields)
        note = _parse_note(form.get("note"))
        files = [(k, v) for k, v in form.multi_items() if isinstance(v, UploadFile)]
        check_file_count(files)
        uploads: list[tuple[int, Upload]] = []
        for key, f in files:
            m = _DOC_KEY.match(key)
            if m is None or int(m.group(1)) not in doc_slots:
                raise HTTPException(422, f"File field '{key}' does not match a document "
                                         "request.")
            index = int(m.group(1))
            if any(i == index for i, _ in uploads):
                raise HTTPException(422, f"Only one file per request: '{key}' sent twice.")
            name = f.filename or "upload"
            content = await f.read(MAX_FILE_BYTES + 1)  # one byte over is enough to reject
            up = _empty_upload(name, f.content_type) if not content else validate_upload(
                name, content)
            uploads.append((index, up))
    finally:
        await form.close()
    if not (uploads or fields or note):
        raise HTTPException(422, "Send at least one file, field or note.")

    async with pool_or_503(request).connection() as conn, conn.transaction():
        # The database decides who may resume: one conditional UPDATE, in the same
        # transaction that stores the reply. A second reply finds the run RUNNING: 409.
        # The claim is bound to this token: a link closed (or expired) since the check
        # above, e.g. by a reply from another tab whose re-check opened a new round, gets 410.
        if not await repo.claim_for_reply(conn, run_id, portal.hash_token(token)):
            try:
                await portal.open_token(conn, token)
            except (TokenUnknown, TokenClosed) as exc:
                _token_error(exc)
            raise HTTPException(409, BUSY)
        attempt = await repo.next_reply_attempt(conn, run_id)
        documents, doc_ids = [], []
        for index, up in uploads:
            doc_id = await repo.add_document(conn, run_id, up.filename, up.mime, up.content,
                                             source="vendor_reply", attempt=attempt)
            doc_ids.append(doc_id)
            documents.append({"id": str(doc_id), "doc_type": doc_slots[index].doc_type})
        reply_id = await repo.add_vendor_reply(conn, run_id, fields, note, doc_ids)
        await portal.close_for_run(conn, run_id)
    log.info("vendor reply %s stored for run %s (attempt %s)", reply_id, run_id, attempt)
    await runner.resume_vendor(run_id, {
        "reply_id": str(reply_id), "attempt": attempt, "fields": fields, "note": note,
        "documents": documents})
    return {"status": "received"}
