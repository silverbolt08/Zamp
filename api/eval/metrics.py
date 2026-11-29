"""Evaluation metrics over per-vendor rows. Pure functions; no I/O."""
from collections import defaultdict

from pydantic import BaseModel


class EvalRow(BaseModel):
    id: str
    expected: str
    got: str
    expected_codes: list[str]
    got_codes: list[str]
    seconds: float


class CodeStats(BaseModel):
    precision: float | None  # None when the code was never raised
    recall: float | None     # None when no vendor should raise it
    support: int             # vendors whose ground truth includes the code
    raised: int              # vendors where the run raised it


class EvalMetrics(BaseModel):
    total: int
    accuracy: float
    false_rejection_rate: float | None
    false_approval_rate: float | None
    per_code: dict[str, CodeStats]
    avg_seconds: float
    confusion: dict[str, dict[str, int]]


def _rate(hits: int, of: int) -> float | None:
    return round(hits / of, 4) if of else None


def compute(rows: list[EvalRow]) -> EvalMetrics:
    n = len(rows)
    correct = sum(r.expected == r.got for r in rows)
    not_rej = [r for r in rows if r.expected != "REJECTED"]
    not_app = [r for r in rows if r.expected != "APPROVED"]
    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    tp: dict[str, int] = defaultdict(int)
    raised: dict[str, int] = defaultdict(int)
    support: dict[str, int] = defaultdict(int)
    for r in rows:
        confusion[r.expected][r.got] += 1
        exp, got = set(r.expected_codes), set(r.got_codes)
        for c in exp:
            support[c] += 1
        for c in got:
            raised[c] += 1
        for c in exp & got:
            tp[c] += 1
    per_code = {c: CodeStats(precision=_rate(tp[c], raised[c]), recall=_rate(tp[c], support[c]),
                             support=support[c], raised=raised[c])
                for c in sorted(set(support) | set(raised))}
    return EvalMetrics(
        total=n,
        accuracy=round(correct / n, 4) if n else 0.0,
        false_rejection_rate=_rate(sum(r.got == "REJECTED" for r in not_rej), len(not_rej)),
        false_approval_rate=_rate(sum(r.got == "APPROVED" for r in not_app), len(not_app)),
        per_code=per_code,
        avg_seconds=round(sum(r.seconds for r in rows) / n, 2) if n else 0.0,
        confusion={k: dict(v) for k, v in confusion.items()},
    )
