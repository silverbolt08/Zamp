"""Vendor portal: link tokens and the vendor-safe list of what the vendor must send.

A token is 32 random bytes (`secrets.token_urlsafe(32)`), bound to one run. Only its SHA-256
hex digest is stored; lookups compare digests, never raw tokens. A token expires after
`portal_token_ttl_days` (14) and is closed when a newer one is issued for the run, when the
vendor's reply is accepted, or (implicitly) once the run is no longer waiting for the vendor.
Raw tokens are never logged: `mask_tokens` / `TokenLogFilter` turn `/portal/<token>` into
`/portal/****`.

Issue list (`portal_issues`): built ONLY from vendor_action checks' `vendor_text`, their
`depends_on` doc types and form-field names, and fixed labels. Never evidence, summaries,
issue codes, check ids or reference values. Mapping, by issue code:

- DOC_MISSING, DOC_STALE: one `document` slot for the `doc:<TYPE>` the check depends on.
- DOC_UNREADABLE: one `document` slot with `doc_type` null ("a clear copy of the file").
- FIELD_INVALID: one `field` input per `field:<name>` the check depends on.
- FIELD_MISMATCH: a `field` input for the form field and a `document` slot for the document
  it was compared with (the text says "re-enter it, or upload the correct document").
- BANK_ACCOUNT_NOT_IN_COMPANY_NAME, NAME_MISMATCH (the account-holder check): a `document`
  slot for the bank proof plus `field` inputs for the new account: account holder name and
  the account number + IFSC (India) or IBAN (EU). The check's other dependencies (legal name,
  signatory) are not offered: the fix is a company account, not a renamed company.
- anything else: a document slot per `doc:` dependency, else a field per `field:` one.

Entries are numbered by `index` (0-based; a reply's files are sent as `doc_<index>`), keep
check-id order (as the vendor email does), and duplicates (same doc type or field asked twice)
are dropped. `request` is the 1-based number of the request item in the vendor email, so the
page can group the inputs under the sentence they answer.
"""
from __future__ import annotations

import hashlib
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from psycopg import AsyncConnection

from vte.config import get_settings
from vte.llm.schemas import field_label
from vte.models import CheckResult, DocType, IssueCode, Outcome

TOKEN_BYTES = 32
MAX_TOKEN_CHARS = 128  # token_urlsafe(32) is 43 characters; anything far longer is junk


class TokenUnknown(Exception):
    """No such token."""


class TokenClosed(Exception):
    """The token was closed or has expired, or its run is no longer waiting for the vendor.
    `busy` is True when the run is RUNNING (a reply is being re-checked) and the token has not
    expired: the route answers 409 then, not 410."""

    def __init__(self, run_id: UUID, busy: bool = False):
        super().__init__("token closed")
        self.run_id = run_id
        self.busy = busy


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def portal_url(token: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/portal/{token}"


async def close_for_run(conn: AsyncConnection, run_id) -> None:
    await conn.execute(
        "UPDATE portal_tokens SET closed_at = now() WHERE run_id = %s AND closed_at IS NULL",
        (run_id,),
    )


async def issue_token(conn: AsyncConnection, run_id) -> str:
    """A new token for the run (earlier open tokens are closed). Returns the raw token: the
    caller puts it in the portal link and never logs it."""
    token = secrets.token_urlsafe(TOKEN_BYTES)
    days = get_settings().portal_token_ttl_days
    await close_for_run(conn, run_id)
    await conn.execute(
        "INSERT INTO portal_tokens (token_hash, run_id, expires_at, created_at) "
        "VALUES (%s, %s, now() + make_interval(days => %s), now())",
        (hash_token(token), run_id, days),
    )
    return token


@dataclass(frozen=True)
class OpenToken:
    run_id: UUID
    expires_at: datetime


async def open_token(conn: AsyncConnection, token: str) -> OpenToken:
    """The token's run and expiry; raises TokenUnknown or TokenClosed."""
    if not token or len(token) > MAX_TOKEN_CHARS:
        raise TokenUnknown()
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT t.run_id, t.expires_at, t.closed_at IS NOT NULL, t.expires_at <= now(), "
            "r.status FROM portal_tokens t JOIN runs r ON r.id = t.run_id "
            "WHERE t.token_hash = %s",
            (hash_token(token),),
        )
        row = await cur.fetchone()
    if row is None:
        raise TokenUnknown()
    run_id, expires_at, closed, expired, status = row
    if closed or expired or status != "PENDING_VENDOR":
        raise TokenClosed(run_id, busy=status == "RUNNING" and not expired)
    return OpenToken(run_id, expires_at)


async def resolve(conn: AsyncConnection, token: str) -> UUID:
    """The run this token answers for; raises TokenUnknown or TokenClosed."""
    return (await open_token(conn, token)).run_id


# --- the vendor-safe issue list ---------------------------------------------------------

_DOC_LABEL = {
    DocType.GST_CERTIFICATE.value: "GST registration certificate",
    DocType.PAN_CARD.value: "PAN card",
    DocType.BANK_PROOF.value: "Cancelled cheque or bank letter",
    DocType.ADDRESS_PROOF.value: "Address proof (dated within the last 90 days)",
    DocType.VAT_CERTIFICATE.value: "VAT registration certificate",
}
_FIELD_LABEL = {
    "bank_account": "Bank account number", "ifsc": "IFSC code", "iban": "IBAN",
    "account_holder_name": "Account holder name", "gstin": "GSTIN", "pan": "PAN",
    "vat_number": "VAT number", "country": "Country", "phone": "Phone number",
    "pincode": "PIN / postal code", "address": "Registered address",
    "legal_name": "Legal name of the company", "email": "E-mail address",
}
_DOC_CODES = {IssueCode.DOC_MISSING, IssueCode.DOC_STALE}
_HOLDER_CODES = {IssueCode.BANK_ACCOUNT_NOT_IN_COMPANY_NAME, IssueCode.NAME_MISMATCH}


@dataclass(frozen=True)
class Issue:
    index: int
    kind: str  # "document" | "field"
    doc_type: str | None
    field: str | None
    label: str
    text: str
    request: int
    # internal, never returned to the vendor
    check_id: str = ""
    issue_code: IssueCode | None = None

    def public(self) -> dict:
        return {"index": self.index, "kind": self.kind, "doc_type": self.doc_type,
                "field": self.field, "label": self.label, "text": self.text,
                "request": self.request}


def _deps(check: CheckResult, prefix: str) -> list[str]:
    return [d[len(prefix):] for d in check.depends_on if d.startswith(prefix)]


def _bank_fields(country: str | None) -> list[str]:
    india = (country or "").strip().upper() in ("IN", "INDIA")
    return ["account_holder_name", "bank_account", "ifsc"] if india else [
        "account_holder_name", "iban"]


def _slots(check: CheckResult, country: str | None) -> list[tuple[str, str | None]]:
    """(kind, doc_type or field) inputs the check asks for, per the mapping above."""
    docs = [d for d in _deps(check, "doc:") if d != DocType.UNKNOWN.value]
    fields = _deps(check, "field:")
    code = check.issue_code
    if code is IssueCode.DOC_UNREADABLE:
        return [("document", None)]
    if code in _DOC_CODES:
        return [("document", d) for d in docs[:1]]
    if code is IssueCode.FIELD_INVALID:
        return [("field", f) for f in fields]
    if code is IssueCode.FIELD_MISMATCH:
        return [("field", f) for f in fields] + [("document", d) for d in docs[:1]]
    if code in _HOLDER_CODES:
        return [("document", DocType.BANK_PROOF.value)] + [
            ("field", f) for f in _bank_fields(country)]
    return [("document", d) for d in docs] or [("field", f) for f in fields]


def portal_issues(checks: dict[str, CheckResult], country: str | None) -> list[Issue]:
    issues: list[Issue] = []
    texts: list[str] = []
    seen: set[tuple[str, str]] = set()
    for check in sorted(checks.values(), key=lambda c: c.check_id):
        if check.outcome is not Outcome.vendor_action or not (check.vendor_text or "").strip():
            continue
        text = check.vendor_text.strip()
        if text not in texts:
            texts.append(text)
        request = texts.index(text) + 1
        for kind, what in _slots(check, country):
            if what is not None:
                if (kind, what) in seen:
                    continue
                seen.add((kind, what))
            if kind == "document":
                label = _DOC_LABEL.get(what, "Document") if what else (
                    "A clear, complete copy of the file we could not read")
            else:
                label = _FIELD_LABEL.get(what, field_label(what).capitalize())
            issues.append(Issue(
                index=len(issues), kind=kind,
                doc_type=what if kind == "document" else None,
                field=what if kind == "field" else None,
                label=label, text=text, request=request,
                check_id=check.check_id, issue_code=check.issue_code))
    return issues


# --- logging --------------------------------------------------------------------------

_TOKEN_IN_PATH = re.compile(r"(/portal/)[^\s/?#\"]+")


def mask_tokens(text: str) -> str:
    return _TOKEN_IN_PATH.sub(r"\g<1>****", text)


class TokenLogFilter(logging.Filter):
    """Masks `/portal/<token>` in a record's message and string arguments (uvicorn's access
    log puts the request path in its args)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = mask_tokens(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(mask_tokens(a) if isinstance(a, str) else a
                                for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: mask_tokens(v) if isinstance(v, str) else v
                           for k, v in record.args.items()}
        return True
