"""Stage nodes: each emits stage_started, computes its checks, saves + emits each one, then
emits stage_finished. Check results, extractions and documents live in Postgres, not state."""
import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from datetime import date
from uuid import UUID

from langgraph.types import interrupt

from vte import email, portal
from vte.checks.catalog import make_result
from vte.checks.consistency import consistency_checks
from vte.checks.format_checks import format_checks
from vte.checks.graph_check import (
    GRAPH_TIMEOUT_S,
    UNAVAILABLE_ID,
    graph_changed,
    graph_stage_checks,
)
from vte.checks.intake import (
    CONFIDENCE_THRESHOLD,
    extract_document,
    extraction_checks,
    intake_checks,
)
from vte.checks.integrity import integrity_checks
from vte.checks.sanctions import sanctions_checks
from vte.db import repo
from vte.db.pool import get_pool
from vte.decision import decide
from vte.events import bus
from vte.graphdb.client import available_driver, graph_dataset
from vte.graphdb.writer import rekey_vendor, set_vendor_status
from vte.identity import vendor_key
from vte.llm import get_provider
from vte.llm.schemas import Extraction
from vte.messages import compose_vendor_message, staff_summary, template_message
from vte.models import CheckResult, Evidence, IssueCode, Outcome, Stage
from vte.workflow import state as wf_state
from vte.workflow.state import RunState

log = logging.getLogger(__name__)

NodeFn = Callable[[RunState], Awaitable[dict]]

_RANK = {"pass": 0, "warn": 1, "fail": 2}
_NEEDS = [  # (outcome, singular, plural) for the stage summary, worst first
    (Outcome.hard_fail, "failed", "failed"),
    (Outcome.vendor_action, "needs vendor action", "need vendor action"),
    (Outcome.staff_review, "needs staff review", "need staff review"),
]
_DECISION_STAGE_STATUS = {
    "APPROVED": "pass", "PENDING_STAFF": "warn", "PENDING_VENDOR": "fail", "REJECTED": "fail",
}


def should_run(check_depends_on: Iterable[str], changed: list[str] | None) -> bool:
    """On resume a check re-runs only if something it depends on changed; None = everything."""
    return changed is None or bool(set(check_depends_on) & set(changed))


def stage_outcome(results: list[CheckResult]) -> tuple[str, str]:
    """(worst status, one-line summary) for a stage's checks."""
    if not results:
        return "pass", "No checks"
    status = max((r.status for r in results), key=_RANK.__getitem__)
    parts = []
    for outcome, one, many in _NEEDS:
        n = sum(r.outcome is outcome for r in results)
        if n:
            parts.append(f"{n} {one if n == 1 else many}")
    if not parts:
        n = len(results)
        return status, f"{n} check{'' if n == 1 else 's'} passed"
    return status, ", ".join(parts)


def _ms_since(t0: float) -> int:
    return round((time.monotonic() - t0) * 1000)


class StageFailed(Exception):
    """A stage raised; carries the stage so the runner can attribute the error event."""

    def __init__(self, stage: Stage, cause: Exception):
        super().__init__(str(cause) or type(cause).__name__)
        self.stage = stage


async def _staged(
    state: RunState, stage: Stage, body: Callable[[], Awaitable[tuple[str, str]]]
) -> None:
    """stage_started, body() -> (status, summary), stage_finished. If body raises, the stage
    still finishes (status fail, "Stage failed") and StageFailed propagates."""
    run_id = state["run_id"]
    await bus.emit(run_id, "stage_started", stage)
    t0 = time.monotonic()
    try:
        status, summary = await body()
    except Exception as exc:
        try:
            await bus.emit(run_id, "stage_finished", stage, {
                "status": "fail", "duration_ms": _ms_since(t0), "summary": "Stage failed"})
        except Exception:
            log.exception("could not emit stage_finished for failed stage %s", stage.value)
        raise StageFailed(stage, exc) from exc
    await bus.emit(run_id, "stage_finished", stage,
                   {"status": status, "duration_ms": _ms_since(t0), "summary": summary})


_NO_LONGER = "No longer applies after the latest re-check"


def _no_longer(check: CheckResult) -> CheckResult:
    return make_result(check.check_id, check.stage, None, _NO_LONGER,
                       "Checks are recomputed when a document or field they depend on changes.",
                       [], check.depends_on)


async def _run_stage(
    state: RunState, stage: Stage, compute: Callable[[], Awaitable[list[CheckResult]]],
    changed: Callable[[], list[str] | None] | None = None,
) -> None:
    """Compute the stage's checks and save the ones that must be (re)saved: all of them on the
    first pass; on a re-check (`changed` not None) only those whose inputs changed, those never
    saved before, and an ok "no longer applies" for a check the stage no longer produces
    although its inputs changed (e.g. the unreadable-file request of a replaced document).
    `changed` defaults to the state's; intake extends it with the new documents' types."""
    run_id = UUID(state["run_id"])

    async def body() -> tuple[str, str]:
        results = await compute()
        ch = changed() if changed is not None else state.get("changed")
        if ch is None:
            todo = results
        else:
            async with get_pool().connection() as conn:
                prior = {k: c for k, c in (await repo.current_checks(conn, run_id)).items()
                         if c.stage is stage}
            fresh = {r.check_id for r in results}
            todo = [r for r in results if r.check_id not in prior or should_run(r.depends_on, ch)]
            todo += [_no_longer(c) for k, c in sorted(prior.items())
                     if k not in fresh and c.summary != _NO_LONGER
                     and should_run(c.depends_on, ch)]
        await _save_and_emit(state, stage, todo)
        # Unchanged checks keep their latest result, which equals a fresh computation.
        return stage_outcome(results)

    await _staged(state, stage, body)


async def _save_and_emit(state: RunState, stage: Stage, results: list[CheckResult]) -> None:
    """Save the results at the current attempt (one transaction), then emit each one. On a
    re-check (attempt > 1) the event payload also says `rechecked: true`."""
    run_id = state["run_id"]
    fresh = [r.model_copy(update={"attempt": state["attempt"]}) for r in results]
    async with get_pool().connection() as conn, conn.transaction():
        for r in fresh:
            await repo.save_check(conn, UUID(run_id), r)
    extra = {"rechecked": True} if state["attempt"] > 1 else {}
    for r in fresh:  # the stream is staff-facing: full payload, reference values included
        await bus.emit(run_id, "check_result", stage, {**r.model_dump(mode="json"), **extra})


async def _load_extractions(run_id: UUID) -> tuple[dict[str, Extraction], dict[str, int]]:
    """Extractions keyed by document id, ordered by (attempt, document id), plus attempts."""
    async with get_pool().connection() as conn:
        rows = await repo.get_extractions(conn, run_id)
    exts = {str(doc_id): Extraction.model_validate(result) for doc_id, _, result in rows}
    return exts, {str(doc_id): attempt for doc_id, attempt, _ in rows}


def _read_note(ext: Extraction) -> str | None:
    notes = ext.raw_notes or ""
    for note in ("llm_unavailable", "ocr_unavailable"):
        if note in notes:
            return note
    return None


def _read_source(provider: object, sha256: str) -> dict:
    """replayed: the reading came from the recorded demo cache (staff-facing only);
    model: the live Gemini model that answered (None for a replay or the fake reader)."""
    replayed = getattr(provider, "was_replayed", None)
    answered_by = getattr(provider, "answered_by", None)
    return {"replayed": bool(replayed(sha256)) if replayed else False,
            "model": answered_by(sha256) if answered_by else None}


def _without(exts: dict[str, Extraction], state: RunState) -> dict[str, Extraction]:
    """Extractions minus the unreadable documents a later upload replaced."""
    replaced = set(state.get("replaced_docs") or [])
    return {k: v for k, v in exts.items() if k not in replaced}


async def intake_node(state: RunState) -> dict:
    """Reads this attempt's new documents, then runs the intake checks. On a re-check, what each
    new document turned out to be (doc:<TYPE>) joins `changed` for every later stage."""
    run_id, attempt = UUID(state["run_id"]), state["attempt"]
    added: set[str] = set()

    async def on_wait(seconds: float, reason: str) -> None:
        await bus.emit(state["run_id"], "rate_limited", Stage.intake,
                       {"seconds": seconds, "reason": reason})

    async def compute() -> list[CheckResult]:
        async with get_pool().connection() as conn:
            docs = await repo.get_documents(conn, run_id)
            read = {doc_id for doc_id, _, _ in await repo.get_extractions(conn, run_id)}
        provider = get_provider(on_wait=on_wait)
        todo = [d for d in docs if d.attempt == attempt and d.id not in read]
        for index, doc in enumerate(todo, start=1):
            ident = {"document_id": str(doc.id), "filename": doc.filename,
                     "index": index, "total": len(todo)}
            await bus.emit(state["run_id"], "document_read_started", Stage.intake, ident)
            t0 = time.monotonic()
            ext = await extract_document(provider, doc)  # no connection held while reading
            async with get_pool().connection() as conn, conn.transaction():
                await repo.save_extraction(conn, run_id, doc.id, attempt,
                                           ext.model_dump(mode="json"))
                await repo.set_document_type(conn, doc.id, ext.doc_type)
            await bus.emit(state["run_id"], "document_read", Stage.intake, {
                **ident, "doc_type": ext.doc_type.value,
                "fields_read": sum(bool(f.value) for f in ext.fields.values()),
                "low_confidence": sum(bool(f.value) and f.confidence < CONFIDENCE_THRESHOLD
                                      for f in ext.fields.values()),
                "duration_ms": _ms_since(t0), "note": _read_note(ext),
                **_read_source(provider, doc.sha256)})
        exts, _ = await _load_extractions(run_id)
        added.update(f"doc:{exts[str(d.id)].doc_type.value}" for d in docs
                     if d.attempt == attempt and str(d.id) in exts)
        return intake_checks(state["submission"], _without(exts, state))

    def changed() -> list[str] | None:
        ch = state.get("changed")
        return None if ch is None else sorted(set(ch) | added)

    await _run_stage(state, Stage.intake, compute, changed)
    ch = changed()
    return {} if ch is None else {"changed": ch}


async def extraction_node(state: RunState) -> dict:
    async def compute() -> list[CheckResult]:
        exts, attempts = await _load_extractions(UUID(state["run_id"]))
        return extraction_checks(_without(exts, state), attempts,
                                 state["submission"].get("country"))

    await _run_stage(state, Stage.extraction, compute)
    return {}


async def format_node(state: RunState) -> dict:
    async def compute() -> list[CheckResult]:
        return format_checks(state["submission"])

    await _run_stage(state, Stage.format, compute)
    return {}


async def consistency_node(state: RunState) -> dict:
    async def compute() -> list[CheckResult]:
        exts, attempts = await _load_extractions(UUID(state["run_id"]))
        return consistency_checks(state["submission"], exts,
                                  date.fromisoformat(state["as_of"]), attempts)

    await _run_stage(state, Stage.consistency, compute)
    return {}


def _email_key(state: RunState, kind: str) -> str:
    """Resend idempotency key: one email per run, attempt, kind and re-run generation."""
    gen = state.get("generation") or 0
    return f"{state['run_id']}:{state['attempt']}:{kind}" + (f":r{gen}" if gen else "")


async def integrity_node(state: RunState) -> dict:
    async def compute() -> list[CheckResult]:
        run_id = UUID(state["run_id"])
        async with get_pool().connection() as conn:
            docs = await repo.get_documents(conn, run_id)
        exts, attempts = await _load_extractions(run_id)
        return integrity_checks(state["submission"], docs, exts, attempts)

    await _run_stage(state, Stage.integrity, compute)
    return {}


async def sanctions_node(state: RunState) -> dict:
    async def compute() -> list[CheckResult]:
        return sanctions_checks(state["submission"])

    await _run_stage(state, Stage.sanctions, compute)
    return {}


_SUPERSEDED = "No longer present in the latest graph check"


def _superseded(check_id: str) -> CheckResult:
    return make_result(check_id, Stage.graph, None, _SUPERSEDED,
                       "Links are re-read from the graph on every graph check.", [], ["graph"])


async def graph_node(state: RunState) -> dict:
    """Upsert the vendor into the relationship graph and check its shared identifiers."""
    run_id = UUID(state["run_id"])
    changed = graph_changed(state.get("changed"))
    out: dict = {}

    async def body() -> tuple[str, str]:
        async with get_pool().connection() as conn:
            prior = {k: c for k, c in (await repo.current_checks(conn, run_id)).items()
                     if c.stage is Stage.graph}
        if prior and not should_run(["graph"], changed):
            return stage_outcome(list(prior.values()))  # nothing it depends on changed
        driver, dataset = available_driver(), graph_dataset(state["dataset"])
        await _rekey_after_reply(state, driver, dataset, out)
        results = await graph_stage_checks(
            driver, dataset, state["submission"], state["run_id"],
            former_keys=out.get("former_keys", state.get("former_keys") or []))
        fresh = {r.check_id for r in results}
        if UNAVAILABLE_ID in fresh:
            # The graph could not be read: that says nothing about the earlier links, so they
            # stay current as they were (not re-saved).
            kept = [c for k, c in prior.items() if k not in fresh]
        else:
            # Link check ids are per linked vendor: one that disappeared must not stay current
            # (nor keep counting towards the risk score). This also clears an earlier
            # graph.unavailable once the graph is readable again.
            results += [_superseded(k) for k, c in sorted(prior.items())
                        if k not in fresh and c.summary != _SUPERSEDED]
            kept = []
        await _save_and_emit(state, Stage.graph, results)
        return stage_outcome(results + kept)

    await _staged(state, Stage.graph, body)
    return out


async def _rekey_after_reply(state: RunState, driver, dataset: str, out: dict) -> None:
    """A reply changed the vendor key (GSTIN / VAT number / legal name): move this run's node
    to the new key before the upsert (R36; the rules are in writer.rekey_vendor). On a graph
    error the old key stays in state, so the next graph check tries again."""
    old, new = state.get("prev_vendor_key"), vendor_key(state["submission"])
    if not old:
        return
    if not new or new == old:
        out["prev_vendor_key"] = None
        return
    if driver is None:
        return
    try:
        async with asyncio.timeout(GRAPH_TIMEOUT_S):
            result = await rekey_vendor(driver, dataset, old, new, state["run_id"])
    except Exception:  # the graph check itself reports an unavailable graph
        log.exception("could not re-key the vendor node of run %s", state["run_id"])
        return
    log.info("run %s: vendor node re-keyed after the reply (%s)", state["run_id"], result)
    out["prev_vendor_key"] = None
    if result == "kept":  # a REJECTED node stays under the old key: keep checking it (R28)
        out["former_keys"] = sorted({*(state.get("former_keys") or []), old})


async def _write_vendor_status(state: RunState, status: str) -> None:
    """Store the run's decision as the vendor's graph status; failures are logged only."""
    driver, key = available_driver(), vendor_key(state["submission"])
    if driver is None or key is None:
        return
    try:
        async with asyncio.timeout(GRAPH_TIMEOUT_S):
            await set_vendor_status(driver, graph_dataset(state["dataset"]), key, status,
                                    run_id=state["run_id"])
    except Exception:
        log.exception("could not write status %s for run %s to the vendor graph",
                      status, state["run_id"])


def _decision_summary(status: str, n_reasons: int) -> str:
    items = f"{n_reasons} item{'' if n_reasons == 1 else 's'}"
    return {
        "APPROVED": "Approved: every check passed",
        "PENDING_VENDOR": f"Waiting on the vendor: {items} to fix",
        "PENDING_STAFF": f"Needs staff review: {items}",
        "REJECTED": f"Rejected: {items} failed",
    }[status]


async def decision_node(state: RunState) -> dict:
    """The only node that sets a terminal or pending run status."""
    run_id = UUID(state["run_id"])
    out: dict = {}

    async def body() -> tuple[str, str]:
        async with get_pool().connection() as conn:
            checks = await repo.current_checks(conn, run_id)
        decision = decide(checks)
        pending = decision.status in ("PENDING_VENDOR", "PENDING_STAFF")
        async with get_pool().connection() as conn, conn.transaction():
            await repo.save_decision(conn, run_id, decision)
            await repo.set_status(conn, run_id, decision.status, pending=pending,
                                  decided=not pending)
        await _write_vendor_status(state, decision.status)
        out["decision"] = decision.model_dump(mode="json")
        await bus.emit(state["run_id"], "decision", Stage.decision, out["decision"])
        return (_DECISION_STAGE_STATUS[decision.status],
                _decision_summary(decision.status, len(decision.reasons)))

    await _staged(state, Stage.decision, body)
    return out


# --- communication, pause and resume ---------------------------------------------------

_PENDING = {"PENDING_VENDOR": "vendor", "PENDING_STAFF": "staff"}
_DELIVERY_SUMMARY = {
    "sent": ("pass", "Message e-mailed to the vendor"),
    "console": ("pass", "Message to the vendor logged (e-mail not configured)"),
    "failed": ("warn", "E-mail to the vendor failed; the message is stored"),
}


def _company(sub: dict) -> str | None:
    return sub.get("company_name") or sub.get("legal_name")


async def communication_node(state: RunState) -> dict:
    """Tell the vendor the decision (with a fresh portal link when we wait for them) and store
    a staff summary next to it (staff only, never e-mailed). Emits message_sent, and paused
    when the run now waits. Run status is set by the decision node, not here (R3)."""
    run_id, status = UUID(state["run_id"]), state["decision"]["status"]
    sub = state["submission"]

    async def body() -> tuple[str, str]:
        async with get_pool().connection() as conn:
            checks = await repo.current_checks(conn, run_id)
            history = await repo.all_checks(conn, run_id)  # superseded results too
        url = None
        if status == "PENDING_VENDOR":
            async with get_pool().connection() as conn, conn.transaction():
                url = portal.portal_url(await portal.issue_token(conn, run_id))
        provider = get_provider()  # fresh per stage (the cache's per-stage state, M11)
        msg, source = await compose_vendor_message(provider, status, checks, url,
                                                   company_name=_company(sub), history=history)
        raw_to = sub.get("email")
        to = raw_to.strip() if isinstance(raw_to, str) else ""
        sent = await email.send(to or None, msg.subject, msg.body,
                                idempotency_key=_email_key(state, "vendor"))
        async with get_pool().connection() as conn, conn.transaction():
            vendor_id = await repo.add_message(
                conn, run_id, "vendor", msg.subject, msg.body, to, sent.delivery,
                sent.provider_id, source=source, portal_url=url)
            await repo.add_message(conn, run_id, "staff", f"Staff summary: {status}",
                                   staff_summary(status, checks), "staff", "console")
        await bus.emit(state["run_id"], "message_sent", Stage.communication, {
            "message_id": str(vendor_id), "audience": "vendor", "subject": msg.subject,
            "delivery": sent.delivery, "source": source})
        return _DELIVERY_SUMMARY[sent.delivery]

    await _staged(state, Stage.communication, body)
    if status in _PENDING:
        await bus.emit(state["run_id"], "paused", payload={"waiting_for": _PENDING[status]})
    return {}


async def await_vendor_node(state: RunState) -> dict:
    """Only the interrupt: LangGraph re-runs this node from its start on resume."""
    reply = interrupt({"waiting_for": "vendor"})
    return {"vendor_reply": reply}


_NOTE_RULE = ("A vendor's free-text note can't be judged by rules: staff read it before the "
              "run can be approved.")


async def apply_vendor_reply_node(state: RunState) -> dict:
    """Merge the vendor's reply into the run, work out what changed, then loop to intake.

    changed: field:<name> for each field whose value differs; doc:<TYPE> for each file sent
    against a document request of that type (intake adds what each new file turned out to
    be); doc:UNKNOWN when new files replace unreadable ones; graph when an identifier field
    changed. Any new upload answers the open "we could not read your file" requests: those
    files are no longer checked (an unreadable file never satisfied a required document, so
    the required-document checks still ask for whatever is missing). A note adds a VENDOR_NOTE
    staff-review check, intake.vendor_note.<attempt>.

    A changed vendor key (GSTIN / VAT number / legal name) is stored on the run in the same
    transaction as the submission, and the old key goes to `prev_vendor_key` for the graph
    stage (R36). An unpinned as_of moves to today (R37).
    """
    reply = state.get("vendor_reply") or {}
    run_id = UUID(state["run_id"])
    attempt = int(reply.get("attempt") or state["attempt"] + 1)
    sub = dict(state["submission"])
    changed: set[str] = set()
    for name, value in (reply.get("fields") or {}).items():
        if sub.get(name) != value:
            changed.add(f"field:{name}")
            sub[name] = value
    docs = reply.get("documents") or []
    changed.update(f"doc:{d['doc_type']}" for d in docs if d.get("doc_type"))
    replaced = list(state.get("replaced_docs") or [])
    if docs:
        async with get_pool().connection() as conn:
            current = await repo.current_checks(conn, run_id)
        for c in current.values():
            if c.issue_code is IssueCode.DOC_UNREADABLE and c.outcome is Outcome.vendor_action:
                doc_id = next((e.document_id for e in c.evidence if e.document_id), None)
                if doc_id and doc_id not in replaced:
                    replaced.append(doc_id)
                    changed.add("doc:UNKNOWN")
    old_key, new_key = vendor_key(state["submission"]), vendor_key(sub)
    rekey = new_key is not None and new_key != old_key
    async with get_pool().connection() as conn, conn.transaction():
        await repo.update_submission(conn, run_id, sub)
        if rekey:
            await repo.set_vendor_key(conn, run_id, new_key)
    ch = graph_changed(sorted(changed))
    await bus.emit(state["run_id"], "resumed", payload={"attempt": attempt, "changed": ch})
    note = (reply.get("note") or "").strip()
    if note:
        excerpt = note if len(note) <= 120 else note[:117] + "..."
        await _save_and_emit({**state, "attempt": attempt}, Stage.intake, [make_result(
            f"intake.vendor_note.{attempt}", Stage.intake, IssueCode.VENDOR_NOTE,
            f'Vendor note: "{excerpt}"', _NOTE_RULE,
            [Evidence(field="note", extracted_value=note)], ["note"])])
    out = {"submission": sub, "attempt": attempt, "changed": ch, "vendor_reply": None,
           "replaced_docs": replaced}
    if rekey:  # an earlier key not yet applied wins: that is the node the graph still has
        out["prev_vendor_key"] = state.get("prev_vendor_key") or old_key
    if not state.get("as_of_pinned"):
        # What the vendor sends now is judged on the day it arrives, so a bill issued after
        # the run started is not dated in the future (R37). A pinned as_of never moves.
        out["as_of"] = wf_state.today().isoformat()
    return out


# --- staff review -----------------------------------------------------------------------


async def await_staff_node(state: RunState) -> dict:
    """Only the interrupt: LangGraph re-runs this node from its start on resume. The resume
    value is the staff decision {decision, note, actor, at}, already stored on the run."""
    decision = interrupt({"waiting_for": "staff"})
    return {"staff_decision": decision}


_STAFF_DECISIONS = ("APPROVED", "REJECTED")


def _staff_note(human: dict, rule: dict | None) -> str:
    """The staff-only record of the human decision, next to the rule decision it settled."""
    rule = rule or {}
    reasons = ", ".join(rule.get("reasons") or []) or "none"
    return "\n".join([
        f"Decision: {human['decision']} (by staff)",
        f"By: {human.get('actor')}",
        f"At: {human.get('at')}",
        "",
        "Note:",
        str(human.get("note") or ""),
        "",
        (f"Rule decision: {rule.get('status')} (risk score {rule.get('risk_score')}; "
         f"reasons: {reasons})"),
    ])


async def finalize_node(state: RunState) -> dict:
    """Finish the run.

    A rule-made APPROVED / REJECTED was already told to the vendor by the communication
    node: nothing is left to do. After await_staff, the staff decision becomes the run's
    final status (decided_at set, the open portal link closed, a staff message recording
    who decided and why), the vendor graph gets the terminal status (which also clears a
    sticky REJECTED on approval; failures are logged only), and the vendor gets the fixed
    APPROVED / REJECTED wording (template only, no reasons, never the staff note). The rule
    decision and risk score stay as they were. Emits staff_decided; the runner then emits
    run_finished.
    """
    human = state.get("staff_decision")
    if not human:
        return {}
    status = human.get("decision")
    if status not in _STAFF_DECISIONS:
        raise ValueError(f"not a staff decision: {status!r}")
    run_id, key = UUID(state["run_id"]), state["run_id"]
    sub = state["submission"]
    # The decision first, in one transaction: once committed, a later failure keeps it (R38).
    # Safe to run again (e.g. recovery re-executing this node after a crash): the run row is
    # locked, and work already done (final status, staff message, vendor message) is skipped.
    staff_subject = f"Staff decision: {status}"
    async with get_pool().connection() as conn, conn.transaction():
        locked = await repo.lock_run_state(conn, run_id)
        already = bool(locked and locked[0] == status and locked[1] is not None)
        if not already:
            await repo.set_status(conn, run_id, status, decided=True)
        await portal.close_for_run(conn, run_id)
        if not await repo.has_message(conn, run_id, "staff", staff_subject):
            await repo.add_message(conn, run_id, "staff", staff_subject,
                                   _staff_note(human, state.get("decision")), "staff", "console")
    await _write_vendor_status(state, status)
    if not already:
        await bus.emit(key, "staff_decided", payload={"decision": status,
                                                      "actor": human.get("actor")})
    msg = template_message(status, {}, None, company_name=_company(sub))
    async with get_pool().connection() as conn:
        if await repo.has_message(conn, run_id, "vendor", msg.subject):
            return {}  # the vendor was already told
    raw_to = sub.get("email")
    to = raw_to.strip() if isinstance(raw_to, str) else ""
    sent = await email.send(to or None, msg.subject, msg.body,
                            idempotency_key=_email_key(state, "final"))
    async with get_pool().connection() as conn, conn.transaction():
        vendor_id = await repo.add_message(conn, run_id, "vendor", msg.subject, msg.body, to,
                                           sent.delivery, sent.provider_id, source="template")
    await bus.emit(key, "message_sent", payload={
        "message_id": str(vendor_id), "audience": "vendor", "subject": msg.subject,
        "delivery": sent.delivery, "source": "template"})
    return {}
