"""LangGraph state for one vendor run. Checks, extractions and documents live in Postgres."""
from datetime import date
from typing import TypedDict


def today() -> date:
    """The workflow's clock (one place, so tests can freeze it)."""
    return date.today()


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
    # True when as_of was given explicitly (demo/eval ?as_of=): it then never moves. Otherwise
    # each vendor reply re-checks against the reply's date (R37).
    as_of_pinned: bool
    # Unreadable documents a later vendor upload replaced: no longer checked (absent in
    # checkpoints written before Task 23: read with .get()).
    replaced_docs: list[str]
    # The vendor key before a reply changed it (GSTIN / VAT number / legal name); the graph
    # stage re-keys the run's vendor node, then clears it (R36).
    prev_vendor_key: str | None
    former_keys: list[str]  # keys of this vendor's REJECTED nodes left behind by a re-key
    # How many times staff re-ran the run after an interruption or error (0 = never): keeps the
    # vendor email idempotency key unique per re-run.
    generation: int


def initial_state(run_id: str, dataset: str, submission: dict, as_of: str,
                  as_of_pinned: bool = False) -> RunState:
    return RunState(
        run_id=run_id, dataset=dataset, submission=submission, attempt=1, changed=None,
        decision=None, vendor_reply=None, staff_decision=None, as_of=as_of,
        as_of_pinned=as_of_pinned, replaced_docs=[], prev_vendor_key=None, former_keys=[], generation=0,
    )
