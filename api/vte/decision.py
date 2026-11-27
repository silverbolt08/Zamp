"""Decision engine: the ONLY place a verdict is reached. The LLM never decides.

Four fixed rules, applied in order over the check results:
  1. If any check is a hard fail, the vendor is REJECTED.
  2. Otherwise, if any check needs the vendor to act (fix or resubmit a
     document or field), the run is PENDING_VENDOR.
  3. Otherwise, if any check needs a human look, the run is PENDING_STAFF.
  4. Otherwise (every check passed), the vendor is APPROVED.

The reasons are the ids of the checks in the deciding class. Separately, a risk
score (0-100) is the sum of severity x 100 over every check with non-zero
severity (including passing checks that carry weight, such as graph links),
capped at 100. An empty run is never approved.
"""

from vte.models import CheckResult, Decision, Outcome

_RULES: list[tuple[Outcome, str]] = [
    (Outcome.hard_fail, "REJECTED"),
    (Outcome.vendor_action, "PENDING_VENDOR"),
    (Outcome.staff_review, "PENDING_STAFF"),
]


def decide(checks: dict[str, CheckResult]) -> Decision:
    if not checks:
        raise ValueError("no checks")

    status = "APPROVED"
    reasons: list[str] = []
    for outcome, rule_status in _RULES:
        ids = sorted(c.check_id for c in checks.values() if c.outcome is outcome)
        if ids:
            status, reasons = rule_status, ids
            break

    points = [(c.check_id, round(c.severity * 100, 1)) for c in checks.values() if c.severity > 0]
    points.sort(key=lambda p: (-p[1], p[0]))
    return Decision(
        status=status,  # type: ignore[arg-type]
        reasons=reasons,
        risk_score=min(100, round(sum(c.severity * 100 for c in checks.values()))),
        risk_breakdown=points,
    )
