"""Runs one vendor's graph as a background task. One task per run, never two at once."""
import asyncio
import logging
from datetime import date
from uuid import UUID

from langgraph.graph.state import CompiledStateGraph

from vte.db import repo
from vte.db.pool import get_pool
from vte.events import bus
from vte.models import RunStatus
from vte.workflow.state import initial_state

log = logging.getLogger(__name__)

# Strong references to running tasks, keyed by run id (asyncio only keeps weak ones).
_tasks: dict[str, asyncio.Task] = {}
_graph: CompiledStateGraph | None = None

_FINISHED = {RunStatus.APPROVED, RunStatus.REJECTED, RunStatus.ERROR,
             # TODO(Task 23): paused runs (PENDING_*) will not emit run_finished; they resume.
             RunStatus.PENDING_VENDOR, RunStatus.PENDING_STAFF}
# Statuses only the decision node sets; a later failure must not turn them into ERROR.
_DECIDED = {s.value for s in (RunStatus.APPROVED, RunStatus.REJECTED,
                              RunStatus.PENDING_VENDOR, RunStatus.PENDING_STAFF)}


def configure(graph: CompiledStateGraph | None) -> None:
    """Set by the app lifespan once the checkpointer is ready."""
    global _graph
    _graph = graph


def is_ready() -> bool:
    return _graph is not None


def is_active(run_id) -> bool:
    task = _tasks.get(str(run_id))
    return task is not None and not task.done()


async def start_run(run_id, as_of: str | None = None) -> None:
    """Schedule the run's graph. `as_of` (ISO date) defaults to today."""
    if _graph is None:
        raise RuntimeError("workflow not configured (checkpointer unavailable)")
    key = str(run_id)
    if is_active(key):
        raise RuntimeError(f"run {key} is already running")
    # Registered before any await, so two concurrent calls cannot both schedule.
    task = asyncio.create_task(_execute(key, as_of or date.today().isoformat()),
                               name=f"run-{key}")
    _tasks[key] = task
    task.add_done_callback(lambda t: _tasks.pop(key, None) if _tasks.get(key) is t else None)


async def _status(run_id: UUID) -> str | None:
    async with get_pool().connection() as conn:
        row = await repo.get_run(conn, run_id)
    return row["status"] if row else None


async def _execute(key: str, as_of: str) -> None:
    run_id = UUID(key)
    try:
        async with get_pool().connection() as conn:
            run = await repo.get_run(conn, run_id)
            if run is None:
                raise LookupError(f"run {key} not found")
            await repo.set_status(conn, run_id, RunStatus.RUNNING)
        await bus.emit(key, "run_started")
        state = initial_state(key, run["dataset"], run["submission"], as_of)
        await _graph.ainvoke(state, {"configurable": {"thread_id": key}})
        status = await _status(run_id)
        if status in {s.value for s in _FINISHED}:
            await bus.emit(key, "run_finished", payload={"status": status})
        else:
            log.warning("run %s returned from the graph with status %s", key, status)
    except asyncio.CancelledError:
        # App shutdown: the run stays RUNNING; recovery marks it INTERRUPTED later.
        raise
    except Exception as exc:
        log.exception("run %s failed", key)
        await _record_failure(run_id, key, exc)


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
    task = _tasks.get(str(run_id))
    if task is not None:
        await asyncio.wait({task})


async def shutdown() -> None:
    """Cancel in-flight runs (app shutdown) and wait for them to unwind."""
    tasks = list(_tasks.values())
    for t in tasks:
        t.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    configure(None)
