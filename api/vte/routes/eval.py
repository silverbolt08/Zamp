"""The latest evaluation run (written by `python -m eval.run`)."""
from fastapi import APIRouter, Request

from vte.routes.runs import pool_or_503

router = APIRouter()


@router.get("/eval/latest")
async def latest(request: Request) -> dict | None:
    async with pool_or_503(request).connection() as conn:
        cur = await conn.execute(
            "SELECT id, started_at, finished_at, llm_mode, metrics, per_vendor FROM eval_runs "
            "WHERE finished_at IS NOT NULL ORDER BY finished_at DESC LIMIT 1")
        row = await cur.fetchone()
    if row is None:
        return None
    rid, started, finished, mode, metrics, per_vendor = row
    return {"id": str(rid), "started_at": started, "finished_at": finished, "llm_mode": mode,
            "metrics": metrics, "per_vendor": sorted(per_vendor.values(), key=_order)}


_DEMO = ["HP", "E1", "E2A", "E2B", "E3", "E4"]


def _order(row: dict) -> tuple:
    """Demo scenarios first in their usual order, then the V-numbered vendors."""
    rid = str(row.get("id", ""))
    return (0, _DEMO.index(rid), "") if rid in _DEMO else (1, 0, rid)
