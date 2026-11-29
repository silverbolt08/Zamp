"""Staff review: a PENDING_STAFF run pauses at await_staff; staff approve or reject it with a
note, which resumes the same run to APPROVED or REJECTED. The rule decision stays stored
beside the human one.

Scenario: eval vendor V25 (legal name differs from the registry's, fuzzy 75-89 ->
REGISTRY_NAME_PARTIAL) reaches PENDING_STAFF with today's checks. V22 (EDIT_METADATA only)
needs the integrity stage: its PENDING_STAFF assertion is carried to Task 26.
"""
import asyncio
import json
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from portal_helpers import detail, events, messages, start

from vte import email
from vte.checks.graph_check import previously_rejected, previously_rejected_check
from vte.db import repo
from vte.graphdb.client import graph_dataset
from vte.graphdb.queries import Standing
from vte.graphdb.writer import set_vendor_status, upsert_vendor
from vte.identity import vendor_key
from vte.main import create_app
from vte.messages import leaks, reference_values
from vte.routes.runs import create_and_start
from vte.routes.uploads import validate_upload
from vte.workflow import build, nodes, runner

SYNTH = Path(__file__).resolve().parent.parent / "synth_out"
AS_OF = "2026-11-27"
NOTE = "Called the vendor: the registry still shows the old name; renamed in 2025."
ACTOR = "Priya Nair (vendor ops)"
NOT_WAITING = {"detail": "This run is not waiting for a staff decision."}


@pytest.fixture
async def api(pg, neo):  # neo: empties demo__test before and after; the lifespan reseeds it
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            client.app = app
            yield client


def _sub(folder: str) -> tuple[dict, list[str]]:
    sub = json.loads((SYNTH / folder / "submission.json").read_text("utf-8"))
    return sub, sub.pop("documents")


async def start_eval(api, vid: str) -> str:
    """Submit an eval vendor through the normal path (dataset demo), as of the build date."""
    sub, names = _sub(f"eval/{vid}")
    uploads = [validate_upload(n, (SYNTH / "eval" / vid / n).read_bytes()) for n in names]
    run_id = await create_and_start(api.app.state.pool, sub, uploads, as_of=AS_OF)
    await runner.wait_idle(run_id)
    return str(run_id)


async def staff(api, run_id: str, decision: str = "APPROVED", note: str = NOTE,
                actor: str = ACTOR):
    return await api.post(f"/api/runs/{run_id}/staff-decision",
                          json={"decision": decision, "note": note, "actor": actor})


async def _graph_status(neo, sub: dict) -> str | None:
    recs, _, _ = await neo.execute_query(
        "MATCH (v:Vendor {dataset: $ds, key: $key}) RETURN v.status",
        ds=graph_dataset("demo"), key=vendor_key(sub))
    return recs[0][0] if recs else None


async def _pending_staff(api) -> tuple[str, dict]:
    run_id = await start_eval(api, "V25")
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_STAFF", {
        k: c["summary"] for k, c in d["checks"].items() if c["outcome"] != "ok"}
    return run_id, d


# -- the pause --------------------------------------------------------------------------------


async def test_pending_staff_run_pauses_at_await_staff(api, pg):
    run_id, d = await _pending_staff(api)
    assert d["decision"]["status"] == "PENDING_STAFF"
    assert d["checks"]["consistency.registry_name"]["issue_code"] == "REGISTRY_NAME_PARTIAL"
    assert d["human_decision"] is None and d["final_decision_by"] is None
    assert d["pending_since"] is not None and d["decided_at"] is None
    assert d["portal_url"] is None  # nothing for the vendor to do
    snapshot = await runner._graph.aget_state({"configurable": {"thread_id": run_id}})
    assert snapshot.next == ("await_staff",)
    evs = await events(pg, run_id)
    types = [t for t, _, _ in evs]
    assert types[-1] == "paused" and evs[-1][2] == {"waiting_for": "staff"}
    assert "run_finished" not in types and "staff_decided" not in types


# -- approve / reject --------------------------------------------------------------------------


async def test_staff_approve_with_note(api, pg, neo, monkeypatch):
    sent = []
    real_send = email.send

    async def spy(to, subject, body, idempotency_key=None):
        sent.append((subject, idempotency_key))
        return await real_send(to, subject, body, idempotency_key=idempotency_key)

    monkeypatch.setattr(nodes.email, "send", spy)
    run_id, before = await _pending_staff(api)
    sub = before["submission"]

    resp = await staff(api, run_id)
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(run_id)

    d = await detail(api, run_id)
    assert d["id"] == run_id and d["status"] == "APPROVED"
    assert d["decision"] == before["decision"]  # the rule decision is untouched
    assert d["decision"]["status"] == "PENDING_STAFF"
    assert d["risk_score"] == before["risk_score"]
    hd = d["human_decision"]
    assert {k: hd[k] for k in ("decision", "note", "actor")} == {
        "decision": "APPROVED", "note": NOTE, "actor": ACTOR}
    assert hd["at"]
    assert d["final_decision_by"] == "staff"
    assert d["decided_at"] is not None and d["pending_since"] is None

    msgs = await messages(pg, run_id)
    vendor = [m for m in msgs if m["audience"] == "vendor"]
    assert len(vendor) == 2  # "being reviewed", then the confirmation
    assert vendor[-1]["subject"] == "Your vendor application is approved"
    assert vendor[-1]["source"] == "template" and vendor[-1]["delivery"] == "console"
    assert vendor[-1]["portal_url"] is None
    staff_msgs = [m for m in msgs if m["audience"] == "staff"]
    note_msg = staff_msgs[-1]
    assert note_msg["subject"] == "Staff decision: APPROVED"
    assert ACTOR in note_msg["body"] and NOTE in note_msg["body"]
    assert "PENDING_STAFF" in note_msg["body"]  # names the rule decision it settled
    assert sent[-1] == ("Your vendor application is approved", f"{run_id}:1:final")

    evs = await events(pg, run_id)
    types = [t for t, _, _ in evs]
    assert types.count("staff_decided") == 1 and types.count("run_finished") == 1
    assert types[-1] == "run_finished" and evs[-1][2] == {"status": "APPROVED"}
    assert types.index("paused") < types.index("staff_decided") < types.index("run_finished")
    assert evs[types.index("staff_decided")][2] == {"decision": "APPROVED", "actor": ACTOR}
    assert await _graph_status(neo, sub) == "APPROVED"


async def test_staff_reject_sends_rejection_without_reasons(api, pg, neo):
    run_id, before = await _pending_staff(api)
    resp = await staff(api, run_id, "REJECTED", note="Name history does not check out.")
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(run_id)

    d = await detail(api, run_id)
    assert d["status"] == "REJECTED" and d["final_decision_by"] == "staff"
    assert d["decision"] == before["decision"]
    assert d["human_decision"]["decision"] == "REJECTED"
    vendor = [m for m in await messages(pg, run_id) if m["audience"] == "vendor"]
    final = vendor[-1]
    assert final["subject"] == "Update on your vendor application"
    assert "unable to proceed" in final["body"]
    text = (final["subject"] + final["body"]).upper()
    for c in d["checks"].values():
        assert c["check_id"].upper() not in text
        if c["issue_code"]:
            assert c["issue_code"] not in text
    async with pg.connection() as conn:
        refs = reference_values(await repo.all_checks(conn, UUID(run_id)))
    assert refs and not leaks(final["subject"] + " " + final["body"], refs,
                              before["submission"].get("company_name"))
    assert "Name history" not in final["body"]  # the staff note never reaches the vendor
    assert await _graph_status(neo, before["submission"]) == "REJECTED"
    types = [t for t, _, _ in await events(pg, run_id)]
    assert types[-1] == "run_finished"


# -- refusals -----------------------------------------------------------------------------------


async def test_staff_decision_validation(api, pg):
    run_id, _ = await _pending_staff(api)
    bad = [
        {"decision": "APPROVED", "note": "   ", "actor": ACTOR},
        {"decision": "APPROVED", "note": "", "actor": ACTOR},
        {"decision": "APPROVED", "note": "x" * 2001, "actor": ACTOR},
        {"decision": "APPROVED", "note": NOTE, "actor": "  "},
        {"decision": "APPROVED", "note": NOTE, "actor": "a" * 101},
        {"decision": "APPROVED", "note": NOTE, "actor": "Priya\nAdmin"},
        {"decision": "PENDING_STAFF", "note": NOTE, "actor": ACTOR},
        {"decision": "approved", "note": NOTE, "actor": ACTOR},
        {"note": NOTE, "actor": ACTOR},
        {"decision": "APPROVED", "actor": ACTOR},
        {"decision": "APPROVED", "note": NOTE},
    ]
    for body in bad:
        resp = await api.post(f"/api/runs/{run_id}/staff-decision", json=body)
        assert resp.status_code == 422, (body, resp.text)
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_STAFF" and d["human_decision"] is None

    missing = "00000000-0000-0000-0000-000000000000"
    resp = await staff(api, missing)
    assert resp.status_code == 404

    # Control characters are dropped, surrounding space stripped; the note keeps its lines.
    resp = await staff(api, run_id, note="  Line one\x00\nLine two\x07  ",
                       actor="  Priya\x1b Nair\t ")
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(run_id)
    hd = (await detail(api, run_id))["human_decision"]
    assert hd["note"] == "Line one\nLine two" and hd["actor"] == "Priya Nair"


async def test_staff_decision_on_decided_or_vendor_pending_run_is_409(api, pg):
    hp = await start(api, "HP")
    assert (await detail(api, hp))["status"] == "APPROVED"
    e3 = await start(api, "E3")
    assert (await detail(api, e3))["status"] == "PENDING_VENDOR"
    for run_id, status in ((hp, "APPROVED"), (e3, "PENDING_VENDOR")):
        resp = await staff(api, run_id, "REJECTED")
        assert resp.status_code == 409 and resp.json() == NOT_WAITING
        d = await detail(api, run_id)
        assert d["status"] == status and d["human_decision"] is None
    assert (await detail(api, hp))["final_decision_by"] == "rules"


async def test_concurrent_staff_decisions_one_wins(api, pg):
    run_id, _ = await _pending_staff(api)
    a, b = await asyncio.gather(staff(api, run_id, "APPROVED", actor="Asha"),
                                staff(api, run_id, "REJECTED", actor="Bilal"))
    assert sorted([a.status_code, b.status_code]) == [202, 409], (a.text, b.text)
    loser = a if a.status_code == 409 else b
    assert loser.json() == NOT_WAITING
    winner = ("APPROVED", "Asha") if a.status_code == 202 else ("REJECTED", "Bilal")
    await runner.wait_idle(run_id)
    d = await detail(api, run_id)
    assert (d["status"], d["human_decision"]["actor"]) == winner
    assert d["human_decision"]["decision"] == winner[0]
    types = [t for t, _, _ in await events(pg, run_id)]
    assert types.count("staff_decided") == 1 and types.count("run_finished") == 1
    # a third decision after the run ended is refused too
    assert (await staff(api, run_id)).status_code == 409


async def test_staff_pause_survives_restart(pg, neo):
    """The await_staff checkpoint is in Postgres: a fresh app resumes it."""
    app = create_app()
    async with (app.router.lifespan_context(app),
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                  base_url="http://test") as client):
        client.app = app
        run_id, _ = await _pending_staff(client)
    assert not runner.is_ready()

    app2 = create_app()
    async with (app2.router.lifespan_context(app2),
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app2),
                                  base_url="http://test") as client):
        resp = await staff(client, run_id)
        assert resp.status_code == 202, resp.text
        await runner.wait_idle(run_id)
        d = await detail(client, run_id)
        assert d["status"] == "APPROVED" and d["human_decision"]["actor"] == ACTOR


async def test_staff_decision_on_a_checkpoint_from_before_await_staff(pg, neo, monkeypatch):
    """Runs that reached PENDING_STAFF before await_staff existed ended their thread there.
    A staff decision still finishes them (as await_staff's output, then finalize)."""
    real = build.route_after_communication

    def old_route(state):  # the pre-Task-24 graph: PENDING_STAFF went straight to the end
        if (state.get("decision") or {}).get("status") == "PENDING_STAFF":
            return build.FINALIZE  # finalize without a staff decision just ends
        return real(state)

    monkeypatch.setattr(build, "route_after_communication", old_route)
    app = create_app()
    async with (app.router.lifespan_context(app),
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                  base_url="http://test") as client):
        client.app = app
        run_id, _ = await _pending_staff(client)
        snapshot = await runner._graph.aget_state({"configurable": {"thread_id": run_id}})
        assert snapshot.next == ()
    monkeypatch.undo()

    app2 = create_app()
    async with (app2.router.lifespan_context(app2),
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app2),
                                  base_url="http://test") as client):
        assert (await staff(client, run_id, "REJECTED")).status_code == 202
        await runner.wait_idle(run_id)
        d = await detail(client, run_id)
        assert d["status"] == "REJECTED" and d["human_decision"]["decision"] == "REJECTED"
        types = [t for t, _, _ in await events(pg, run_id)]
        assert types.count("staff_decided") == 1 and types[-1] == "run_finished"


# -- R28: a previously rejected vendor resubmitting ----------------------------------------------


def test_previously_rejected_only_counts_another_runs_rejection():
    rejected = Standing("REJECTED", "2026-11-20T10:00:00+00:00", "run-a")
    assert previously_rejected(rejected, "run-b")
    assert not previously_rejected(rejected, "run-a")  # this run's own write, never flagged
    assert previously_rejected(Standing("REJECTED", None, None), "run-b")  # seeded
    for status in ("APPROVED", "UNDER_REVIEW", "PENDING_STAFF", None):
        assert not previously_rejected(Standing(status, "2026-11-20", "run-a"), "run-b")
    assert not previously_rejected(None, "run-b")
    c = previously_rejected_check(rejected)
    assert c.summary == "Previously rejected vendor is resubmitting (REJECTED on 2026-11-20)"
    assert c.outcome.value == "staff_review" and c.vendor_text is None
    assert c.evidence[0].reference_value == "REJECTED on 2026-11-20"
    assert previously_rejected_check(Standing("REJECTED", None, None)).summary.endswith(
        "(REJECTED on an earlier date)")



async def test_previously_rejected_vendor_goes_to_staff_then_approval_clears_it(api, pg, neo):
    sub, _ = _sub("scenarios/HP")
    ds = graph_dataset("demo")
    # The same vendor was rejected by an earlier run.
    await upsert_vendor(neo, ds, sub, "earlier-run", "UNDER_REVIEW")
    await set_vendor_status(neo, ds, vendor_key(sub), "REJECTED", run_id="earlier-run")

    run_id = await start(api, "HP")  # clean on every check: would be auto-approved
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_STAFF", d["checks"]
    c = d["checks"]["graph.previously_rejected"]
    assert c["issue_code"] == "GRAPH_LINK_REVIEW" and c["outcome"] == "staff_review"
    assert c["severity"] == 1.0 and c["vendor_text"] is None
    assert c["summary"].startswith("Previously rejected vendor is resubmitting")
    assert any("REJECTED" in (e["reference_value"] or "") for e in c["evidence"])
    assert d["decision"]["reasons"] == ["graph.previously_rejected"]
    assert await _graph_status(neo, sub) == "REJECTED"  # still sticky while pending
    vendor = [m for m in await messages(pg, run_id) if m["audience"] == "vendor"]
    assert "reject" not in vendor[-1]["body"].lower()

    assert (await staff(api, run_id)).status_code == 202
    await runner.wait_idle(run_id)
    assert (await detail(api, run_id))["status"] == "APPROVED"
    assert await _graph_status(neo, sub) == "APPROVED"  # the terminal decision clears it

    again = await start(api, "HP")  # the next submission is no longer flagged
    d = await detail(api, again)
    assert d["status"] == "APPROVED" and "graph.previously_rejected" not in d["checks"]


async def test_seeded_rejected_vendor_resubmitting_is_flagged(api, neo):
    """A REJECTED node written by the seed (no run) counts as rejected before this run."""
    sub, _ = _sub("scenarios/HP")
    await upsert_vendor(neo, graph_dataset("demo"), sub, None, "REJECTED")
    d = await detail(api, await start(api, "HP"))
    assert d["status"] == "PENDING_STAFF"
    assert "graph.previously_rejected" in d["checks"]


# -- fix round 1: idempotent finalize, no duplicate error, R28 hardening ---------------------


async def test_finalize_twice_does_its_work_once(api, pg, neo):
    run_id, _ = await _pending_staff(api)
    assert (await staff(api, run_id)).status_code == 202
    await runner.wait_idle(run_id)
    before = await detail(api, run_id)
    state = (await runner._graph.aget_state(runner._config(run_id))).values
    assert state["staff_decision"]["decision"] == "APPROVED"

    await nodes.finalize_node(state)  # e.g. recovery re-executing finalize after a crash

    after = await detail(api, run_id)
    assert after["status"] == "APPROVED" and after["decided_at"] == before["decided_at"]
    msgs = await messages(pg, run_id)
    assert sum(m["subject"] == "Staff decision: APPROVED" for m in msgs) == 1
    finals = [m for m in msgs if m["audience"] == "vendor"][1:]
    assert len(finals) == 1
    assert sum(t == "staff_decided" for t, _, _ in await events(pg, run_id)) == 1


async def test_resume_after_first_pass_error_reports_nothing_twice(api, pg):
    run_id, _ = await _pending_staff(api)
    async with pg.connection() as conn:
        await repo.set_status(conn, UUID(run_id), "ERROR")
    n = len(await events(pg, run_id))
    await runner._resume(run_id, {"decision": "APPROVED", "note": NOTE, "actor": ACTOR},
                         None, runner.AWAIT_STAFF, None)
    assert len(await events(pg, run_id)) == n  # no second error / run_finished
    assert (await detail(api, run_id))["status"] == "ERROR"


async def test_rejected_node_left_under_an_old_key_still_flags(neo):
    from vte.checks.graph_check import graph_stage_checks
    ds = graph_dataset("demo")
    old_sub, _ = _sub("scenarios/HP")
    await upsert_vendor(neo, ds, old_sub, "earlier-run", "UNDER_REVIEW")
    await set_vendor_status(neo, ds, vendor_key(old_sub), "REJECTED", run_id="earlier-run")
    new_sub = {**old_sub, "legal_name": old_sub["legal_name"] + " Renamed"}
    assert vendor_key(new_sub) != vendor_key(old_sub)

    plain = await graph_stage_checks(neo, ds, new_sub, "this-run")
    flagged = await graph_stage_checks(neo, ds, new_sub, "this-run",
                                       former_keys=[vendor_key(old_sub)])
    assert "graph.previously_rejected" not in {c.check_id for c in plain}
    assert "graph.previously_rejected" in {c.check_id for c in flagged}


async def test_hard_fail_still_rejects_a_previously_rejected_vendor(api, neo):
    sub, _ = _sub("scenarios/E1")
    ds = graph_dataset("demo")
    await upsert_vendor(neo, ds, sub, "earlier-run", "UNDER_REVIEW")
    await set_vendor_status(neo, ds, vendor_key(sub), "REJECTED", run_id="earlier-run")
    run_id = await start(api, "E1")
    d = await detail(api, run_id)
    assert d["status"] == "REJECTED"
    assert d["checks"]["graph.previously_rejected"]["outcome"] == "staff_review"


async def test_staff_input_drops_invisible_characters_and_caps_raw_size(api, pg):
    run_id, _ = await _pending_staff(api)
    resp = await staff(api, run_id, note="\u200b\u202e \u2066", actor=ACTOR)
    assert resp.status_code == 422  # nothing visible left
    resp = await staff(api, run_id, note="x" * 20001)
    assert resp.status_code == 422
    resp = await staff(api, run_id, note="ok\u200b note", actor="Pri\u202eya")
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(run_id)
    hd = (await detail(api, run_id))["human_decision"]
    assert hd["note"] == "ok note" and hd["actor"] == "Priya"
