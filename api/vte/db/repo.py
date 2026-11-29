"""Postgres repository. Every function takes an open AsyncConnection; callers own transactions."""

import hashlib
from uuid import UUID, uuid4

from psycopg import AsyncConnection
from psycopg.rows import class_row, dict_row
from psycopg.types.json import Jsonb

from vte.models import (
    CheckResult,
    Decision,
    DocumentMeta,
    DocumentRow,
    MessageOut,
    RunDetail,
    RunSummary,
)

_DOC_COLS = "id, run_id, filename, mime, size_bytes, sha256, content, doc_type, source, attempt"
_COMPANY = "COALESCE(submission->>'company_name', submission->>'legal_name')"


async def create_run(
    conn: AsyncConnection,
    dataset: str,
    scenario_id: str | None,
    submission: dict,
    vendor_key: str | None = None,
) -> UUID:
    run_id = uuid4()
    key = vendor_key or submission.get("vendor_key") or scenario_id or str(run_id)
    await conn.execute(
        "INSERT INTO runs (id, dataset, scenario_id, vendor_key, status, submission) "
        "VALUES (%s, %s, %s, %s, 'QUEUED', %s)",
        (run_id, dataset, scenario_id, key, Jsonb(submission)),
    )
    return run_id


async def add_document(
    conn: AsyncConnection,
    run_id: UUID,
    filename: str,
    mime: str,
    content: bytes,
    source: str,
    attempt: int,
    doc_type: str | None = None,
) -> UUID:
    doc_id = uuid4()
    await conn.execute(
        "INSERT INTO documents (id, run_id, filename, mime, size_bytes, sha256, content, "
        "doc_type, source, attempt) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (doc_id, run_id, filename, mime, len(content), hashlib.sha256(content).hexdigest(),
         content, doc_type, source, attempt),
    )  # fmt: skip
    return doc_id


async def get_documents(conn: AsyncConnection, run_id: UUID) -> list[DocumentRow]:
    async with conn.cursor(row_factory=class_row(DocumentRow)) as cur:
        await cur.execute(
            f"SELECT {_DOC_COLS} FROM documents WHERE run_id = %s ORDER BY created_at, id",
            (run_id,),
        )
        return await cur.fetchall()


async def get_document(conn: AsyncConnection, run_id: UUID, doc_id: UUID) -> DocumentRow | None:
    async with conn.cursor(row_factory=class_row(DocumentRow)) as cur:
        await cur.execute(
            f"SELECT {_DOC_COLS} FROM documents WHERE run_id = %s AND id = %s", (run_id, doc_id)
        )
        return await cur.fetchone()


async def save_extraction(
    conn: AsyncConnection, run_id: UUID, document_id: UUID, attempt: int, result: dict
) -> None:
    await conn.execute(
        "INSERT INTO extractions (run_id, document_id, attempt, result) VALUES (%s, %s, %s, %s)",
        (run_id, document_id, attempt, Jsonb(result)),
    )


async def save_check(conn: AsyncConnection, run_id: UUID, result: CheckResult) -> None:
    await conn.execute(
        "INSERT INTO check_results (run_id, check_id, attempt, result) VALUES (%s, %s, %s, %s)",
        (run_id, result.check_id, result.attempt, Jsonb(result.model_dump(mode="json"))),
    )


async def current_checks(conn: AsyncConnection, run_id: UUID) -> dict[str, CheckResult]:
    """Latest attempt per check_id (ties broken by insertion order)."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT DISTINCT ON (check_id) check_id, result FROM check_results "
            "WHERE run_id = %s ORDER BY check_id, attempt DESC, id DESC",
            (run_id,),
        )
        return {
            r["check_id"]: CheckResult.model_validate(r["result"]) for r in await cur.fetchall()
        }


async def set_status(
    conn: AsyncConnection,
    run_id: UUID,
    status: str,
    *,
    pending: bool = False,
    decided: bool = False,
) -> None:
    status = getattr(status, "value", status)
    await conn.execute(
        "UPDATE runs SET status = %s, updated_at = now(), "
        "pending_since = CASE WHEN %s THEN now() ELSE NULL END, "
        "decided_at = CASE WHEN %s THEN now() ELSE decided_at END WHERE id = %s",
        (status, pending, decided, run_id),
    )


async def save_decision(conn: AsyncConnection, run_id: UUID, decision: Decision) -> None:
    await conn.execute(
        "UPDATE runs SET rule_decision = %s, risk_score = %s, updated_at = now() WHERE id = %s",
        (Jsonb(decision.model_dump(mode="json")), decision.risk_score, run_id),
    )


async def save_human_decision(conn: AsyncConnection, run_id: UUID, payload: dict) -> None:
    await conn.execute(
        "UPDATE runs SET human_decision = %s, updated_at = now() WHERE id = %s",
        (Jsonb(payload), run_id),
    )


async def get_run_detail(conn: AsyncConnection, run_id: UUID) -> RunDetail:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT id, dataset, scenario_id, status, submission, rule_decision, human_decision, "
            "risk_score, created_at, updated_at, pending_since, decided_at FROM runs WHERE id = %s",
            (run_id,),
        )
        row = await cur.fetchone()
        if row is None:
            raise LookupError(f"run {run_id} not found")
        await cur.execute(
            "SELECT id, filename, mime, size_bytes, doc_type, source, attempt FROM documents "
            "WHERE run_id = %s ORDER BY created_at, id",
            (run_id,),
        )
        docs = [DocumentMeta(**d) for d in await cur.fetchall()]
    rule_decision = row.pop("rule_decision")
    return RunDetail(
        **row,
        checks=await current_checks(conn, run_id),
        decision=Decision.model_validate(rule_decision) if rule_decision else None,
        documents=docs,
        portal_url=await open_portal_url(conn, run_id),
        messages=await get_messages(conn, run_id),
    )


async def list_runs(
    conn: AsyncConnection, status: str | None = None, q: str | None = None,
    dataset: str | None = None,
) -> list[RunSummary]:
    sql = (
        f"SELECT id, dataset, scenario_id, {_COMPANY} AS company_name, "
        "status, risk_score, created_at, pending_since, decided_at FROM runs"
    )
    where, params = [], []
    if dataset:
        where.append("dataset = %s")
        params.append(dataset)
    if status:
        where.append("status = %s")
        params.append(getattr(status, "value", status))
    if q:
        where.append(f"COALESCE({_COMPANY}, '') ILIKE %s ESCAPE '\\'")
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params.append(f"%{escaped}%")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY created_at DESC, id"
    async with conn.cursor(row_factory=class_row(RunSummary)) as cur:
        await cur.execute(sql, params)
        return await cur.fetchall()


async def get_run(conn: AsyncConnection, run_id: UUID) -> dict | None:
    """Core run fields (id, dataset, scenario_id, status, submission), or None."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT id, dataset, scenario_id, status, submission FROM runs WHERE id = %s",
            (run_id,),
        )
        return await cur.fetchone()


async def set_document_type(conn: AsyncConnection, document_id: UUID, doc_type: str) -> None:
    await conn.execute(
        "UPDATE documents SET doc_type = %s WHERE id = %s",
        (getattr(doc_type, "value", doc_type), document_id),
    )


async def get_extractions(conn: AsyncConnection, run_id: UUID) -> list[tuple[UUID, int, dict]]:
    """Latest extraction per document as (document_id, document attempt, result),
    ordered by (attempt, document_id)."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT document_id, attempt, result FROM ("
            "  SELECT DISTINCT ON (e.document_id) e.document_id, d.attempt, e.result "
            "  FROM extractions e JOIN documents d ON d.id = e.document_id "
            "  WHERE e.run_id = %s ORDER BY e.document_id, e.id DESC"
            ") latest ORDER BY attempt, document_id",
            (run_id,),
        )
        return [(r[0], r[1], r[2]) for r in await cur.fetchall()]


async def all_checks(conn: AsyncConnection, run_id: UUID) -> list[CheckResult]:
    """Every check result the run ever saved (all attempts, superseded ones too), oldest
    first."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT result FROM check_results WHERE run_id = %s ORDER BY id", (run_id,))
        return [CheckResult.model_validate(r[0]) for r in await cur.fetchall()]


async def update_submission(conn: AsyncConnection, run_id: UUID, submission: dict) -> None:
    await conn.execute(
        "UPDATE runs SET submission = %s, updated_at = now() WHERE id = %s",
        (Jsonb(submission), run_id),
    )


async def set_vendor_key(conn: AsyncConnection, run_id: UUID, key: str) -> None:
    await conn.execute(
        "UPDATE runs SET vendor_key = %s, updated_at = now() WHERE id = %s", (key, run_id))


async def add_message(
    conn: AsyncConnection,
    run_id: UUID,
    audience: str,
    subject: str,
    body: str,
    recipient: str,
    delivery: str,
    provider_id: str | None = None,
    source: str | None = None,
    portal_url: str | None = None,
) -> UUID:
    msg_id = uuid4()
    # clock_timestamp(): messages written in one transaction still keep their order.
    await conn.execute(
        "INSERT INTO messages (id, run_id, audience, subject, body, recipient, delivery, "
        "provider_id, source, portal_url, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp())",
        (msg_id, run_id, audience, subject, body, recipient, delivery, provider_id, source,
         portal_url),
    )  # fmt: skip
    return msg_id


async def interrupt_running(conn: AsyncConnection) -> list[UUID]:
    """Startup recovery: runs left RUNNING or QUEUED by a stopped process become INTERRUPTED."""
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE runs SET status = 'INTERRUPTED', updated_at = now() "
            "WHERE status IN ('RUNNING', 'QUEUED') RETURNING id")
        return [r[0] for r in await cur.fetchall()]


async def claim_for_rerun(conn: AsyncConnection, run_id: UUID) -> bool:
    """INTERRUPTED / ERROR -> RUNNING in one statement; the human decision of an earlier pass is
    cleared (it belonged to the pass that failed). False if the run is in any other state."""
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE runs SET status = 'RUNNING', human_decision = NULL, pending_since = NULL, "
            "decided_at = NULL, updated_at = now() "
            "WHERE id = %s AND status IN ('INTERRUPTED', 'ERROR') RETURNING id", (run_id,))
        return await cur.fetchone() is not None


async def max_document_attempt(conn: AsyncConnection, run_id: UUID) -> int:
    cur = await conn.execute("SELECT COALESCE(max(attempt), 1) FROM documents WHERE run_id = %s",
                             (run_id,))
    return (await cur.fetchone())[0]


async def lock_run_state(conn: AsyncConnection, run_id: UUID) -> tuple[str, object] | None:
    """(status, decided_at) with the run row locked until the transaction ends."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT status, decided_at FROM runs WHERE id = %s FOR UPDATE", (run_id,))
        row = await cur.fetchone()
    return (row[0], row[1]) if row else None


async def has_message(conn: AsyncConnection, run_id: UUID, audience: str, subject: str) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT 1 FROM messages WHERE run_id = %s AND audience = %s AND subject = %s LIMIT 1",
            (run_id, audience, subject))
        return await cur.fetchone() is not None


async def get_messages(conn: AsyncConnection, run_id: UUID) -> list[MessageOut]:
    async with conn.cursor(row_factory=class_row(MessageOut)) as cur:
        await cur.execute(
            "SELECT id, audience, subject, body, recipient, delivery, provider_id, source, "
            "portal_url, created_at FROM messages WHERE run_id = %s ORDER BY created_at, id",
            (run_id,),
        )
        return await cur.fetchall()


async def open_portal_url(conn: AsyncConnection, run_id: UUID) -> str | None:
    """The portal link of the latest vendor message that issued a token, while that token is
    still open (not closed, not expired). Earlier tokens are closed when a new one is issued,
    so only the latest can be open."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT portal_url FROM messages WHERE run_id = %s AND audience = 'vendor' "
            "AND portal_url IS NOT NULL ORDER BY created_at DESC, id DESC LIMIT 1",
            (run_id,),
        )
        row = await cur.fetchone()
        if row is None or "/portal/" not in row[0]:
            return None
        token = row[0].rsplit("/portal/", 1)[1]
        await cur.execute(
            "SELECT 1 FROM portal_tokens WHERE token_hash = %s AND run_id = %s "
            "AND closed_at IS NULL AND expires_at > now()",
            (hashlib.sha256(token.encode()).hexdigest(), run_id),
        )
        return row[0] if await cur.fetchone() else None


async def claim_for_reply(conn: AsyncConnection, run_id: UUID, token_hash: str) -> bool:
    """Move a run waiting for the vendor to RUNNING through this token. False if the run was
    not waiting (someone else claimed it, or it moved on) or the token is no longer open
    (closed by an earlier reply or a newer link, or expired). One conditional statement: two
    replies cannot both win, and a link from an earlier round can never act on a later one."""
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE runs SET status = 'RUNNING', pending_since = NULL, updated_at = now() "
            "WHERE id = %s AND status = 'PENDING_VENDOR' AND EXISTS ("
            "  SELECT 1 FROM portal_tokens t WHERE t.token_hash = %s AND t.run_id = runs.id"
            "  AND t.closed_at IS NULL AND t.expires_at > now()) RETURNING id",
            (run_id, token_hash),
        )
        return await cur.fetchone() is not None


async def claim_for_staff(conn: AsyncConnection, run_id: UUID, human_decision: dict) -> bool:
    """Move a run waiting for staff review to RUNNING and store the human decision, in one
    conditional statement: of two concurrent decisions exactly one wins, and a run that is
    not PENDING_STAFF (waiting for the vendor, running, decided) is never touched."""
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE runs SET status = 'RUNNING', pending_since = NULL, human_decision = %s, "
            "updated_at = now() WHERE id = %s AND status = 'PENDING_STAFF' RETURNING id",
            (Jsonb(human_decision), run_id),
        )
        return await cur.fetchone() is not None


async def run_exists(conn: AsyncConnection, run_id: UUID) -> bool:
    async with conn.cursor() as cur:
        await cur.execute("SELECT 1 FROM runs WHERE id = %s", (run_id,))
        return await cur.fetchone() is not None


async def next_reply_attempt(conn: AsyncConnection, run_id: UUID) -> int:
    """Attempt number for a new vendor reply: the submission is attempt 1, reply n is n + 1.
    Call inside the claiming transaction (the claim holds the run's row lock)."""
    async with conn.cursor() as cur:
        await cur.execute("SELECT count(*) FROM vendor_replies WHERE run_id = %s", (run_id,))
        return (await cur.fetchone())[0] + 2


async def add_vendor_reply(
    conn: AsyncConnection, run_id: UUID, fields: dict, note: str | None,
    document_ids: list[UUID],
) -> UUID:
    reply_id = uuid4()
    await conn.execute(
        "INSERT INTO vendor_replies (id, run_id, fields, note, document_ids) "
        "VALUES (%s, %s, %s, %s, %s)",
        (reply_id, run_id, Jsonb(fields), note, document_ids),
    )
    return reply_id
