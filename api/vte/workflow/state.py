"""LangGraph state for one vendor run. Checks, extractions and documents live in Postgres."""
from typing import TypedDict


class RunState(TypedDict):
    run_id: str
    dataset: str
    submission: dict
    attempt: int
    # None = check everything; otherwise "doc:<TYPE>" / "field:<name>" / "graph" keys
    changed: list[str] | None
    decision: dict | None
    vendor_reply: dict | None
    staff_decision: dict | None
    as_of: str  # ISO date the date-sensitive checks are evaluated against
    # Unreadable documents a later vendor upload replaced: no longer checked (absent in
    # checkpoints written before Task 23: read with .get()).
    replaced_docs: list[str]


def initial_state(run_id: str, dataset: str, submission: dict, as_of: str) -> RunState:
    return RunState(
        run_id=run_id, dataset=dataset, submission=submission, attempt=1, changed=None,
        decision=None, vendor_reply=None, staff_decision=None, as_of=as_of, replaced_docs=[],
    )
