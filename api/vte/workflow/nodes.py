"""Stage nodes: each emits stage_started, computes its checks, saves + emits each one, then
emits stage_finished. Check results, extractions and documents live in Postgres, not state."""
import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from datetime import date
from uuid import UUID

from vte.checks.catalog import make_result
from vte.checks.consistency import consistency_checks
from vte.checks.format_checks import format_checks
from vte.checks.graph_check import (
    GRAPH_TIMEOUT_S, UNAVAILABLE_ID, graph_changed, graph_stage_checks)
from vte.checks.intake import (
    CONFIDENCE_THRESHOLD, extract_document, extraction_checks, intake_checks)
from vte.db import repo
from vte.db.pool import get_pool
from vte.decision import decide
from vte.events import bus
from vte.graphdb.client import available_driver, graph_dataset
from vte.graphdb.writer import set_vendor_status
from vte.identity import vendor_key
from vte.llm import get_provider
from vte.llm.schemas import Extraction
from vte.models import CheckResult, Outcome, Stage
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


async def _run_stage(
    state: RunState, stage: Stage, compute: Callable[[], Awaitable[list[CheckResult]]]
) -> None:
    async def body() -> tuple[str, str]:
        results = await compute()
        changed = state.get("changed")
        await _save_and_emit(state, stage,
                             [r for r in results if should_run(r.depends_on, changed)])
        # Unchanged checks keep their latest result, which equals a fresh computation.
        return stage_outcome(results)

    await _staged(state, stage, body)


async def _save_and_emit(state: RunState, stage: Stage, results: list[CheckResult]) -> None:
    """Save the results at the current attempt (one transaction), then emit each one."""
    run_id = state["run_id"]
    fresh = [r.model_copy(update={"attempt": state["attempt"]}) for r in results]
    async with get_pool().connection() as conn, conn.transaction():
        for r in fresh:
            await repo.save_check(conn, UUID(run_id), r)
    for r in fresh:  # the stream is staff-facing: full payload, reference values included
        await bus.emit(run_id, "check_result", stage, r.model_dump(mode="json"))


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


async def intake_node(state: RunState) -> dict:
    run_id, attempt = UUID(state["run_id"]), state["attempt"]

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
        return intake_checks(state["submission"], exts)

    await _run_stage(state, Stage.intake, compute)
    return {}


async def extraction_node(state: RunState) -> dict:
    async def compute() -> list[CheckResult]:
        exts, attempts = await _load_extractions(UUID(state["run_id"]))
        return extraction_checks(exts, attempts, state["submission"].get("country"))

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


_SUPERSEDED = "No longer present in the latest graph check"


def _superseded(check_id: str) -> CheckResult:
    return make_result(check_id, Stage.graph, None, _SUPERSEDED,
                       "Links are re-read from the graph on every graph check.", [], ["graph"])


async def graph_node(state: RunState) -> dict:
    """Upsert the vendor into the relationship graph and check its shared identifiers."""
    run_id = UUID(state["run_id"])
    changed = graph_changed(state.get("changed"))

    async def body() -> tuple[str, str]:
        async with get_pool().connection() as conn:
            prior = {k: c for k, c in (await repo.current_checks(conn, run_id)).items()
                     if c.stage is Stage.graph}
        if prior and not should_run(["graph"], changed):
            return stage_outcome(list(prior.values()))  # nothing it depends on changed
        results = await graph_stage_checks(available_driver(), graph_dataset(state["dataset"]),
                                           state["submission"], state["run_id"])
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
    return {}


async def _write_vendor_status(state: RunState, status: str) -> None:
    """Store the run's decision as the vendor's graph status; failures are logged only."""
    driver, key = available_driver(), vendor_key(state["submission"])
    if driver is None or key is None:
        return
    try:
        async with asyncio.timeout(GRAPH_TIMEOUT_S):
            await set_vendor_status(driver, graph_dataset(state["dataset"]), key, status)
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
