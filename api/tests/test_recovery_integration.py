"""Startup recovery (RUNNING/QUEUED -> INTERRUPTED) and re-running interrupted or failed runs."""
import json
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from portal_helpers import detail, events, start

from vte.db import repo
from vte.identity import vendor_key
from vte.main import create_app
from vte.routes.uploads import validate_upload
from vte.workflow import nodes, runner

HP = Path(__file__).resolve().parent.parent / "synth_out" / "scenarios" / "HP"


def _client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def api(pg, neo):
    app = create_app()
    async with app.router.lifespan_context(app):
        async with _client(app) as client:
            client.app = app
            yield client


async def _stranded_hp(pg, status: str) -> UUID:
    """An HP run whose process died before it ran: stored, never started."""
    sub = json.loads((HP / "submission.json").read_text("utf-8"))
    names = sub.pop("documents")
    async with pg.connection() as conn:
        rid = await repo.create_run(conn, "demo", "HP", sub, vendor_key=vendor_key(sub))
        for n in names:
            u = validate_upload(n, (HP / n).read_bytes())
            await repo.add_document(conn, rid, u.filename, u.mime, u.content,
                                    source="submission", attempt=1)
        await repo.set_status(conn, rid, status)
    return rid


async def test_startup_marks_running_as_interrupted(pg, neo):
    running = await _stranded_hp(pg, "RUNNING")
    queued = await _stranded_hp(pg, "QUEUED")
    app = create_app()
    async with app.router.lifespan_context(app), _client(app) as api:
        for rid in (running, queued):
            d = await detail(api, str(rid))
            assert d["status"] == "INTERRUPTED"
            evs = await events(pg, str(rid))
            assert ("error", None, {"message": "Server restarted during this run"}) in evs
            assert evs[-1] == ("run_finished", None, {"status": "INTERRUPTED"})


async def test_second_process_does_not_recover(pg, neo):
    running = await _stranded_hp(pg, "RUNNING")
    app = create_app(recover=False)
    async with app.router.lifespan_context(app):
        async with pg.connection() as conn:
            assert (await repo.get_run(conn, running))["status"] == "RUNNING"


async def test_rerun_interrupted_run_finishes(api, pg):
    rid = await _stranded_hp(pg, "INTERRUPTED")
    resp = await api.post(f"/api/runs/{rid}/rerun")
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(rid)
    d = await detail(api, str(rid))
    assert d["status"] == "APPROVED", {k: c["summary"] for k, c in d["checks"].items()
                                       if c["outcome"] != "ok"}
    assert ("run_started", None, {"rerun": True}) in await events(pg, str(rid))


async def test_rerun_after_error_redoes_the_run_with_a_new_email_key(api, pg, monkeypatch):
    keys = []
    real = nodes.email.send

    async def spy(to, subject, body, idempotency_key=None):
        keys.append(idempotency_key)
        return await real(to, subject, body, idempotency_key=idempotency_key)

    monkeypatch.setattr(nodes.email, "send", spy)
    run_id = await start(api, "E3")  # PENDING_VENDOR, one vendor email
    async with pg.connection() as conn:
        await repo.set_status(conn, UUID(run_id), "ERROR")
        await conn.execute("UPDATE runs SET human_decision = '{\"decision\": \"APPROVED\"}' "
                           "WHERE id = %s", (run_id,))
    assert (await api.post(f"/api/runs/{run_id}/rerun")).status_code == 202
    await runner.wait_idle(run_id)
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_VENDOR" and d["human_decision"] is None
    assert keys == [f"{run_id}:1:vendor", f"{run_id}:1:vendor:r1"]
    assert d["portal_url"]  # a fresh link for the new message


async def test_rerun_only_for_interrupted_or_error(api, pg):
    run_id = await start(api, "HP")
    resp = await api.post(f"/api/runs/{run_id}/rerun")
    assert resp.status_code == 409
    assert resp.json() == {"detail": "Only an interrupted or failed run can be re-run."}
    missing = await api.post("/api/runs/00000000-0000-0000-0000-000000000000/rerun")
    assert missing.status_code == 404
