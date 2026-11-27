import asyncio

import pytest

from vte.checks.catalog import IssueCode, make_result
from vte.db import repo
from vte.events import EventBus
from vte.models import Decision, Stage

pytestmark = pytest.mark.integration


async def new_run(pool, **sub):
    async with pool.connection() as conn:
        return await repo.create_run(conn, "demo", "s1", {"company_name": "Acme Ltd", **sub})


async def test_latest_check_wins(pg):
    rid = await new_run(pg)
    fail = make_result("format.pan", Stage.format, IssueCode.FIELD_INVALID, "bad", "r", [], [],
                       vendor_text="Fix PAN.")  # fmt: skip
    ok = make_result("format.pan", Stage.format, None, "good", "r", [], [])
    async with pg.connection() as conn:
        await repo.save_check(conn, rid, fail.model_copy(update={"attempt": 1}))
        await repo.save_check(conn, rid, ok.model_copy(update={"attempt": 2}))
        cur = await repo.current_checks(conn, rid)
    assert cur["format.pan"].attempt == 2
    assert cur["format.pan"].status == "pass"


async def test_documents_status_decision_and_listing(pg):
    rid = await new_run(pg)
    async with pg.connection() as conn:
        did = await repo.add_document(
            conn, rid, "a.pdf", "application/pdf", b"hello", "submission", 1
        )
        d = await repo.get_document(conn, rid, did)
        assert d.size_bytes == 5 and len(d.sha256) == 64 and d.content == b"hello"
        assert await repo.get_document(conn, rid, rid) is None
        assert len(await repo.get_documents(conn, rid)) == 1
        await repo.set_status(conn, rid, "PENDING_STAFF", pending=True)
        dec = Decision(
            status="PENDING_STAFF", reasons=["a"], risk_score=20, risk_breakdown=[("a", 0.2)]
        )
        await repo.save_decision(conn, rid, dec)
        await repo.save_human_decision(conn, rid, {"decision": "approve"})
        detail = await repo.get_run_detail(conn, rid)
        assert detail.status == "PENDING_STAFF" and detail.pending_since
        assert detail.decision.reasons == ["a"] and detail.risk_score == 20
        assert detail.human_decision == {"decision": "approve"}
        assert detail.documents[0].filename == "a.pdf"
        assert not hasattr(detail.documents[0], "content")
        assert [s.company_name for s in await repo.list_runs(conn, "PENDING_STAFF", "acme")] == [
            "Acme Ltd"
        ]
        assert await repo.list_runs(conn, "APPROVED", None) == []
        await repo.set_status(conn, rid, "APPROVED", decided=True)
        d2 = await repo.get_run_detail(conn, rid)
        assert d2.pending_since is None and d2.decided_at


async def test_emit_persists_and_publishes(pg):
    rid = await new_run(pg)
    bus = EventBus(pool_getter=lambda: pg)
    q = bus.subscribe(rid)
    eid = await bus.emit(rid, "stage_started", "format", {"n": 1})
    ev = await asyncio.wait_for(q.get(), 1)
    assert ev["id"] == eid and ev["type"] == "stage_started" and ev["payload"] == {"n": 1}
    rows = await bus.replay(rid, 0)
    assert [r["id"] for r in rows] == [eid] and rows[0] == ev
    assert await bus.replay(rid, eid) == []
    bus.unsubscribe(rid, q)
    await bus.emit(rid, "run_finished")
    assert q.empty()
