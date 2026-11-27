"""Shared limits and validation for multipart upload routes (run submission, portal reply).

Apply `UPLOAD_ROUTE_LIMITS` to the route decorator: FastAPI then rejects a request whose
Content-Length exceeds the cap with 413 before the body is read, and counts streamed
(chunked) bytes, aborting with 413 at the same cap. The handler never runs in either case.
"""
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, UploadFile

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 10
MAX_REQUEST_BYTES = 101 * 1024 * 1024  # 10 files x 10 MB plus form fields and multipart framing

UPLOAD_ROUTE_LIMITS: dict[str, Any] = {"max_body_size": MAX_REQUEST_BYTES}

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


def check_file_count(files: list[UploadFile]) -> None:
    """Call before reading any file's content."""
    if len(files) > MAX_FILES:
        raise HTTPException(422, f"Too many files: at most {MAX_FILES} per upload.")


async def read_uploads(files: list[UploadFile]) -> list[Upload]:
    check_file_count(files)
    uploads = []
    for f in files:
        content = await f.read(MAX_FILE_BYTES + 1)  # one byte over is enough to reject
        uploads.append(validate_upload(f.filename or "upload", content))
    return uploads
