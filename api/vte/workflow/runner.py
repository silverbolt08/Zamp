"""Runs one vendor's graph as a background task. One invocation per run at a time.

Each run has an asyncio.Lock held for the whole of a graph invocation (first pass or resume),
so a resume that arrives while the first pass is still finishing (between the vendor message
and the interrupt) waits for it instead of racing it. Who may resume at all is decided in the
database (the portal reply's or the staff decision's conditional claim); the lock and the "is
the thread waiting at await_vendor / await_staff" check are the in-process second guard.

After an invocation returns, a checkpoint with pending `next` nodes means the run is paused
(waiting for the vendor or for staff): no run_finished. run_finished is emitted only for
APPROVED, REJECTED (by the rules, or by staff once finalize has run) and ERROR. The checkpoint
lives in Postgres, so a paused run can be resumed by a fresh process after a restart.

Failures (R38, superseding R23 m2 for PENDING_*): a failure after an APPROVED or REJECTED
decision keeps that status. A failure after a PENDING decision but before the pause ends the
run ERROR: it was never paused, so it cannot be resumed. A failure only in the bookkeeping
after a genuine pause (reading the checkpoint or status back) is logged and leaves the
paused run as it is.
"""
import asyncio
import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from vte.db import repo
from vte.db.pool import get_pool
from vte.events import bus
from vte.models import RunStatus
from vte.workflow import state as wf_state
from vte.workflow.build import AWAIT_STAFF, AWAIT_VENDOR
from vte.workflow.state import initial_state

log = logging.getLogger(__name__)

# Strong references to running tasks, keyed by run id (asyncio only keeps weak ones). A resume
# queued behind a finishing first pass replaces the entry; it holds the earlier task itself.
_tasks: dict[str, asyncio.Task] = {}
_locks: dict[str, asyncio.Lock] = {}
_graph: CompiledStateGraph | None = None

# Checkpoints are written before the next step starts (M14): after a crash a resume never
# re-runs a step whose effects were already committed.
DURABILITY = "sync"
_FINISHED = {s.value for s in (RunStatus.APPROVED, RunStatus.REJECTED, RunStatus.ERROR)}
# R38: terminal decisions survive a later failure; a PENDING status does not (a run that
# failed before reaching its pause cannot be resumed, so it ends ERROR).
_DECIDED = {s.value for s in (RunStatus.APPROVED, RunStatus.REJECTED)}


def configure(graph: CompiledStateGraph | None) -> None:
    """Set by the app lifespan once the checkpointer is ready."""
    global _graph
    _graph = graph
    _locks.clear()  # locks belong to the event loop of the app that made them


def is_ready() -> bool:
    return _graph is not None


def is_active(run_id) -> bool:
    task = _tasks.get(str(run_id))
    return task is not None and not task.done()


def _config(key: str) -> dict:
    return {"configurable": {"thread_id": key}}


def _lock(key: str) -> asyncio.Lock:
    return _locks.setdefault(key, asyncio.Lock())


def _track(key: str, task: asyncio.Task) -> None:
    _tasks[key] = task
    task.add_done_callback(lambda t: _forget(key, t))


def _forget(key: str, task: asyncio.Task) -> None:
    """Drop a finished task, and the run's lock once nothing holds or waits for it."""
    if _tasks.get(key) is task:
        _tasks.pop(key, None)
    lock = _locks.get(key)
    if key not in _tasks and lock is not None and not lock.locked():
        _locks.pop(key, None)


async def start_run(run_id, as_of: str | None = None) -> None:
    """Schedule the run's graph. `as_of` (ISO date) defaults to today; given explicitly it
    is pinned for every later re-check too (R37)."""
    if _graph is None:
        raise RuntimeError("workflow not configured (checkpointer unavailable)")
    key = str(run_id)
    if is_active(key):
        raise RuntimeError(f"run {key} is already running")
    pinned = as_of is not None
    # Registered before any await, so two concurrent calls cannot both schedule.
    _track(key, asyncio.create_task(
        _execute(key, as_of or wf_state.today().isoformat(), pinned), name=f"run-{key}"))


async def resume_vendor(run_id, reply: dict) -> None:
    """Resume a run paused at await_vendor with the vendor's reply, in the background.

    The caller has already claimed the run (status RUNNING) and stored the reply in the same
    transaction. The task is scheduled before anything else can fail; it emits vendor_replied
    (once it holds the run's lock, so always after `paused`) and the resume emits resumed."""
    if _graph is None:
        raise RuntimeError("workflow not configured (checkpointer unavailable)")
    key = str(run_id)
    prev = _tasks.get(key)
    _track(key, asyncio.create_task(_resume(key, reply, prev, AWAIT_VENDOR, _vendor_replied),
                                    name=f"resume-{key}"))


async def resume_staff(run_id, payload: dict) -> None:
    """Resume a run paused at await_staff with the staff decision {decision, note, actor, at},
    in the background. The caller has already claimed the run (status RUNNING) and stored the
    decision in the same statement. Only schedules: finalize emits staff_decided, and this
    runner emits run_finished once the graph returns."""
    if _graph is None:
        raise RuntimeError("workflow not configured (checkpointer unavailable)")
    key = str(run_id)
    prev = _tasks.get(key)
    _track(key, asyncio.create_task(_resume(key, payload, prev, AWAIT_STAFF, None),
                                    name=f"staff-{key}"))


async def _vendor_replied(key: str, reply: dict) -> None:
    await bus.emit(key, "vendor_replied", payload={
        "reply_id": reply.get("reply_id"), "attempt": reply.get("attempt"),
        "documents": len(reply.get("documents") or []),
        "fields": sorted(reply.get("fields") or {}), "note": bool(reply.get("note"))})


async def _status(run_id: UUID) -> str | None:
    async with get_pool().connection() as conn:
        row = await repo.get_run(conn, run_id)
    return row["status"] if row else None


async def _execute(key: str, as_of: str, pinned: bool = False) -> None:
    run_id = UUID(key)
    async with _lock(key):
        try:
            async with get_pool().connection() as conn:
                run = await repo.get_run(conn, run_id)
                if run is None:
                    raise LookupError(f"run {key} not found")
                await repo.set_status(conn, run_id, RunStatus.RUNNING)
            await bus.emit(key, "run_started")
            state = initial_state(key, run["dataset"], run["submission"], as_of, pinned)
            await _graph.ainvoke(state, _config(key), durability=DURABILITY)
        except asyncio.CancelledError:
            # App shutdown: the run stays RUNNING; recovery marks it INTERRUPTED later.
            raise
        except Exception as exc:
            log.exception("run %s failed", key)
            await _record_failure(run_id, key, exc)
            return
        await _after_invoke(key, run_id)


async def recover_interrupted() -> list[str]:
    """Startup: a run this process cannot be running (RUNNING / QUEUED left by a stopped
    process) becomes INTERRUPTED, with an error event and run_finished so open pages settle.
    Staff can re-run it."""
    async with get_pool().connection() as conn:
        ids = [str(i) for i in await repo.interrupt_running(conn)]
    for key in ids:
        try:
            await bus.emit(key, "error", payload={"message": "Server restarted during this run"})
            await bus.emit(key, "run_finished", payload={"status": RunStatus.INTERRUPTED.value})
        except Exception:
            log.exception("could not report the interruption of run %s", key)
    if ids:
        log.warning("marked %d run(s) INTERRUPTED after a restart", len(ids))
    return ids


async def rerun(run_id) -> None:
    """Run an INTERRUPTED / ERROR run again from the start, in the background. The caller has
    already claimed it (status RUNNING). The old checkpoint thread is replaced by a fresh one;
    documents and earlier extractions stay, so only unread documents are read again; every check
    is recomputed and saved again at the run's latest attempt."""
    if _graph is None:
        raise RuntimeError("workflow not configured (checkpointer unavailable)")
    key = str(run_id)
    if is_active(key):
        raise RuntimeError(f"run {key} is already running")
    _track(key, asyncio.create_task(_rerun(key), name=f"rerun-{key}"))


async def _rerun(key: str) -> None:
    run_id = UUID(key)
    async with _lock(key):
        try:
            old = (await _graph.aget_state(_config(key))).values or {}
            await _graph.checkpointer.adelete_thread(key)
            async with get_pool().connection() as conn:
                run = await repo.get_run(conn, run_id)
                attempt = await repo.max_document_attempt(conn, run_id)
            pinned = bool(old.get("as_of_pinned"))
            as_of = old.get("as_of") if pinned else wf_state.today().isoformat()
            state = initial_state(key, run["dataset"], run["submission"],
                                  as_of or wf_state.today().isoformat(), pinned)
            state.update(attempt=attempt, generation=(old.get("generation") or 0) + 1,
                         former_keys=old.get("former_keys") or [])
            await bus.emit(key, "run_started", payload={"rerun": True})
            await _graph.ainvoke(state, _config(key), durability=DURABILITY)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("re-run of %s failed", key)
            await _record_failure(run_id, key, exc)
            return
        await _after_invoke(key, run_id)


class NotWaiting(RuntimeError):
    """The run's checkpoint is not paused at the node the resume is for."""


def _ended_awaiting_staff(snapshot) -> bool:
    """A finished thread whose rule decision was PENDING_STAFF and that has no staff decision
    yet (written by the graph before Task 24, which ended there)."""
    values = snapshot.values or {}
    return (not snapshot.next and not values.get("staff_decision")
            and (values.get("decision") or {}).get("status") == "PENDING_STAFF")


async def _resume(key: str, value: dict, prev: asyncio.Task | None, node: str,
                  announce: Callable[[str, dict], Awaitable[None]] | None) -> None:
    run_id = UUID(key)
    if prev is not None and not prev.done():
        await asyncio.wait({prev})  # holds the lock anyway; this keeps the reference alive
    async with _lock(key):
        try:
            if await _status(run_id) == RunStatus.ERROR.value:
                # The first pass failed after this resume was claimed (e.g. a staff click
                # before the pause, then communication failed): it already reported the
                # error and run_finished once; never report them twice.
                log.warning("run %s ended in ERROR before its resume could run", key)
                return
        except Exception:
            log.exception("run %s: could not read its status before resuming", key)
        if announce is not None:
            try:
                await announce(key, value)
            except Exception:
                log.exception("could not announce the resume of run %s", key)
        try:
            snapshot = await _graph.aget_state(_config(key))
            if node in snapshot.next:
                await _graph.ainvoke(Command(resume=value), _config(key), durability=DURABILITY)
            elif node == AWAIT_STAFF and _ended_awaiting_staff(snapshot):
                # Reached PENDING_STAFF before the await_staff node existed: its thread ended
                # there. Record the decision as await_staff's output, then run finalize.
                log.info("run %s: staff decision on a pre-await_staff checkpoint", key)
                await _graph.aupdate_state(_config(key), {"staff_decision": value},
                                           as_node=AWAIT_STAFF)
                await _graph.ainvoke(None, _config(key), durability=DURABILITY)
            else:
                raise NotWaiting(f"run {key} is not waiting at {node} "
                                 f"(next: {list(snapshot.next)})")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("resuming run %s failed", key)
            await _record_failure(run_id, key, exc)
            return
        await _after_invoke(key, run_id)


async def _after_invoke(key: str, run_id: UUID) -> None:
    """Paused, finished or neither, after the graph returned normally. Its own failures are
    only logged: the graph's work is committed, and a paused run must stay resumable."""
    try:
        await _report_outcome(key, run_id)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("run %s: could not read back its outcome; status left as stored", key)


async def _report_outcome(key: str, run_id: UUID) -> None:
    snapshot = await _graph.aget_state(_config(key))
    status = await _status(run_id)
    if snapshot.next:  # interrupted: the checkpoint waits for a resume
        log.info("run %s paused (%s) before %s", key, status, list(snapshot.next))
    elif status in _FINISHED:
        await bus.emit(key, "run_finished", payload={"status": status})
    else:
        log.warning("run %s returned from the graph with status %s", key, status)


async def _record_failure(run_id: UUID, key: str, exc: Exception) -> None:
    try:
        status = await _status(run_id)
        if status in _DECIDED:
            # The decision already committed: never overwrite it with ERROR.
            log.error("run %s failed after its decision (%s); status kept", key, status)
            await bus.emit(key, "run_finished", payload={"status": status})
            return
        async with get_pool().connection() as conn:
            await repo.set_status(conn, run_id, RunStatus.ERROR)
        stage = getattr(exc, "stage", None)
        await bus.emit(key, "error", stage, {"message": str(exc) or type(exc).__name__})
        await bus.emit(key, "run_finished", payload={"status": RunStatus.ERROR.value})
    except Exception:
        log.exception("could not record failure of run %s", key)


async def wait_idle(run_id) -> None:
    """Test helper: wait until the run's task (if any) has finished."""
    while True:
        task = _tasks.get(str(run_id))
        if task is None or task.done():
            return
        await asyncio.wait({task})


async def shutdown() -> None:
    """Cancel in-flight runs (app shutdown) and wait for them to unwind."""
    tasks = list(_tasks.values())
    for t in tasks:
        t.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    configure(None)
