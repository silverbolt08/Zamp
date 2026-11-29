"""Dashboard summary: counts, pending order, stuck reasons and average time to approval."""
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from psycopg.types.json import Jsonb

from vte.checks.catalog import make_result
from vte.db import repo
from vte.main import create_app
from vte.models import IssueCode, Stage

NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
async def api(pg, neo):
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


async def _run(conn, name, status, created, decided=None, pending=None, dataset="demo",
               reasons=(), checks=()):
    rid = await repo.create_run(conn, dataset, None, {"company_name": name})
    for c in checks:
        await repo.save_check(conn, rid, c)
    await conn.execute(
        "UPDATE runs SET status=%s, created_at=%s, decided_at=%s, pending_since=%s, "
        "rule_decision=%s WHERE id=%s",
        (status, created, decided, pending,
         Jsonb({"status": status, "reasons": list(reasons), "risk_score": 0,
                "risk_breakdown": []}), rid))
    return rid


def _check(cid, code, vendor=False):
    return make_result(cid, Stage.intake, code, "x", "rule", [], [],
                       vendor_text="Please upload it." if vendor else None)


async def test_summary(api, pg):
    async with pg.connection() as conn:
        await _run(conn, "A", "APPROVED", NOW - timedelta(hours=10), NOW - timedelta(hours=8))
        await _run(conn, "B", "APPROVED", NOW - timedelta(hours=10), NOW - timedelta(hours=6))
        older = await _run(conn, "C", "PENDING_VENDOR", NOW - timedelta(hours=30),
                           pending=NOW - timedelta(hours=24), reasons=["intake.required.X"],
                           checks=[_check("intake.required.X", IssueCode.DOC_MISSING, True)])
        newer = await _run(conn, "D", "PENDING_STAFF", NOW - timedelta(hours=5),
                           pending=NOW - timedelta(hours=2), reasons=["c.n"],
                           checks=[_check("c.n", IssueCode.REGISTRY_NAME_PARTIAL)])
        await _run(conn, "E", "REJECTED", NOW, NOW)
        await _run(conn, "Eval", "APPROVED", NOW - timedelta(hours=100), NOW, dataset="eval")

    s = (await api.get("/api/dashboard/summary")).json()
    assert s["counts"] == {"APPROVED": 2, "PENDING_VENDOR": 1, "PENDING_STAFF": 1,
                           "REJECTED": 1, "RUNNING": 0, "ERROR": 0}
    assert [p["run_id"] for p in s["pending"]] == [str(older), str(newer)]
    assert s["pending"][0]["company"] == "C" and 23.9 < s["pending"][0]["waiting_hours"] < 24.2
    assert s["avg_hours_to_approval"] == 3.0
    assert {r["issue_code"]: r["count"] for r in s["top_stuck_reasons"]} == {
        "DOC_MISSING": 1, "REGISTRY_NAME_PARTIAL": 1}
    assert all(r["label"] != r["issue_code"] for r in s["top_stuck_reasons"])

    demo_only = (await api.get("/api/runs", params={"dataset": "demo"})).json()
    assert "Eval" not in {r["company_name"] for r in demo_only}


async def test_empty_summary(api, pg):
    s = (await api.get("/api/dashboard/summary")).json()
    assert s["pending"] == [] and s["avg_hours_to_approval"] is None
    assert set(s["counts"].values()) == {0}


async def test_eval_latest(api, pg):
    assert (await api.get("/api/eval/latest")).json() is None
    async with pg.connection() as conn:
        await conn.execute(
            "INSERT INTO eval_runs (id, finished_at, llm_mode, metrics, per_vendor) VALUES "
            "(gen_random_uuid(), now(), 'cache', %s, %s)",
            (Jsonb({"accuracy": 1.0}), Jsonb({"HP": {"id": "HP", "got": "APPROVED"}})))
    body = (await api.get("/api/eval/latest")).json()
    assert body["llm_mode"] == "cache" and body["metrics"]["accuracy"] == 1.0
    assert body["per_vendor"] == [{"id": "HP", "got": "APPROVED"}]
