"""Dashboard summary over the demo dataset (evaluation runs are excluded)."""
from collections import Counter
from datetime import UTC, datetime

from fastapi import APIRouter, Request

from vte.db import repo
from vte.routes.runs import pool_or_503

router = APIRouter()

COUNTED = ("APPROVED", "PENDING_VENDOR", "PENDING_STAFF", "REJECTED", "RUNNING", "ERROR")

# Plain words for why a run is stuck (staff-facing).
ISSUE_LABEL = {
    "DOC_MISSING": "A required document is missing",
    "DOC_STALE": "Address proof is too old",
    "DOC_UNREADABLE": "A document could not be opened",
    "FIELD_INVALID": "A detail is in the wrong format",
    "FIELD_MISMATCH": "Form and document details differ",
    "BANK_ACCOUNT_NOT_IN_COMPANY_NAME": "Bank account not in the company's name",
    "NAME_MISMATCH": "Company name differs",
    "LOW_CONFIDENCE": "Document could not be read with confidence",
    "GSTIN_NOT_IN_REGISTRY": "GSTIN not found in the registry",
    "REGISTRY_NAME_PARTIAL": "Registry name only partly matches",
    "NAME_PARTIAL_MATCH": "Name only partly matches",
    "EDIT_METADATA": "A document shows signs of editing",
    "SANCTIONS_POSSIBLE": "Possible watchlist match",
    "GRAPH_LINK_REVIEW": "Shares details with another vendor",
    "VENDOR_NOTE": "The vendor left a note",
}


def _hours(delta) -> float:
    return round(delta.total_seconds() / 3600, 2)


@router.get("/dashboard/summary")
async def summary(request: Request) -> dict:
    now = datetime.now(UTC)
    async with pool_or_503(request).connection() as conn:
        cur = await conn.execute(
            "SELECT id, COALESCE(submission->>'company_name', submission->>'legal_name'), "
            "status, pending_since, created_at, decided_at, rule_decision "
            "FROM runs WHERE dataset = 'demo'")
        rows = await cur.fetchall()
        counts = dict.fromkeys(COUNTED, 0)
        pending, approvals = [], []
        stuck: Counter[str] = Counter()
        for run_id, company, status, since, created, decided, rule in rows:
            if status in counts:
                counts[status] += 1
            if status == "APPROVED" and decided:
                approvals.append(_hours(decided - created))
            if status in ("PENDING_VENDOR", "PENDING_STAFF"):
                waiting = since or created
                pending.append({"run_id": str(run_id), "company": company, "status": status,
                                "waiting_since": waiting.isoformat(),
                                "waiting_hours": _hours(now - waiting)})
                checks = await repo.current_checks(conn, run_id)
                codes = {checks[c].issue_code.value for c in (rule or {}).get("reasons", [])
                         if c in checks and checks[c].issue_code}
                stuck.update(codes)
    pending.sort(key=lambda p: p["waiting_since"])
    return {
        "counts": counts,
        "pending": pending,
        "top_stuck_reasons": [{"issue_code": c, "label": ISSUE_LABEL.get(c, c), "count": n}
                              for c, n in sorted(stuck.items(), key=lambda x: (-x[1], x[0]))[:5]],
        "avg_hours_to_approval": round(sum(approvals) / len(approvals), 2) if approvals else None,
    }
