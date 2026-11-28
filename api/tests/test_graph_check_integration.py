"""Graph check stage: shared-identifier links to other vendors, with paths, and the graph API."""
import hashlib
import json
from pathlib import Path

import httpx
import pytest

from vte.checks.graph_check import (
    graph_changed,
    graph_checks,
    graph_stage_checks,
    unavailable_check,
)
from vte.decision import decide
from vte.graphdb.queries import Link, shared_links, subgraph
from vte.graphdb.writer import seed, upsert_vendor
from vte.identity import vendor_key
from vte.main import create_app
from vte.models import IssueCode, Outcome
from vte.workflow import nodes, runner

SYNTH = Path(__file__).resolve().parent.parent / "synth_out"
AS_OF = "2026-11-27"
DS = "test"
DEMO_GRAPH = "demo__test"  # the workflow's graph dataset under GRAPH_DATASET_SUFFIX=__test


def _sub(folder: str) -> dict:
    sub = json.loads((SYNTH / folder / "submission.json").read_text("utf-8"))
    sub.pop("documents", None)
    return sub


def _h8(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:8]


def _link(label, status, weight, display="X", other="Other Co", key="K|OTHER"):
    return Link(identifier_label=label, identifier_display=display, other_key=key,
                other_name=other, other_status=status, weight=weight)


# -- pure: graph_checks --------------------------------------------------------------------


def test_no_links_is_one_ok_check():
    [r] = graph_checks("Acme Pvt Ltd", [])
    assert r.check_id == "graph.no_links" and r.outcome is Outcome.ok and r.severity == 0
    assert r.depends_on == ["graph"]


def test_bank_shared_with_rejected_is_hard_fail_with_path():
    [r] = graph_checks("Meridian Polymers Pvt Ltd", [
        _link("BankAccount", "REJECTED", 1.0, "****4417", "Apex Global Traders", "27X|APEX")])
    assert r.check_id == f"graph.bank_account.{_h8('27X|APEX')}"
    assert r.issue_code is IssueCode.SHARED_BANK_WITH_REJECTED
    assert r.outcome is Outcome.hard_fail
    assert r.summary == ("Meridian Polymers Pvt Ltd → Bank account ****4417 ← "
                         "Apex Global Traders (REJECTED)")
    assert r.vendor_text is None and r.depends_on == ["graph"]
    assert r.evidence[0].reference_value == "Apex Global Traders"


@pytest.mark.parametrize("label, status, code, outcome, severity", [
    ("PAN", "REJECTED", IssueCode.SHARED_PAN_WITH_REJECTED, Outcome.hard_fail, 1.0),
    ("BankAccount", "APPROVED", IssueCode.GRAPH_LINK_REVIEW, Outcome.staff_review, 1.0),
    ("PAN", "UNDER_REVIEW", IssueCode.GRAPH_LINK_REVIEW, Outcome.staff_review, 0.9),
    ("GSTIN", "APPROVED", IssueCode.GRAPH_LINK_REVIEW, Outcome.staff_review, 0.9),
    ("GSTIN", "REJECTED", IssueCode.GRAPH_LINK_REVIEW, Outcome.staff_review, 0.9),
    ("Signatory", "APPROVED", IssueCode.GRAPH_LINK_REVIEW, Outcome.staff_review, 0.5),
    ("Phone", "REJECTED", IssueCode.GRAPH_LINK_REVIEW, Outcome.staff_review, 0.4),
    ("Address", "REJECTED", None, Outcome.ok, 0.3),
    ("Address", "APPROVED", None, Outcome.ok, 0.1),  # registered-agent office weight
    ("EmailDomain", "REJECTED", None, Outcome.ok, 0.2),
])
def test_link_outcomes(label, status, code, outcome, severity):
    weight = {"BankAccount": 1.0, "PAN": 0.9, "GSTIN": 0.9, "Signatory": 0.5, "Phone": 0.4,
              "EmailDomain": 0.2}.get(label, severity)
    [r] = graph_checks("This Co", [_link(label, status, weight)])
    assert (r.issue_code, r.outcome, r.severity) == (code, outcome, severity)


def test_one_check_per_link_and_labels_read_humanly():
    results = graph_checks("This Co", [
        _link("Phone", "APPROVED", 0.4, "+91 98111 40562", "Lotus", "A"),
        _link("EmailDomain", "APPROVED", 0.2, "x.example", "Lotus", "A"),
        _link("Phone", "APPROVED", 0.4, "+91 98111 40562", "Other", "B"),
    ])
    assert len({r.check_id for r in results}) == 3
    assert results[0].summary == "This Co → Phone +91 98111 40562 ← Lotus (APPROVED)"
    assert "Email domain x.example" in results[1].summary


def test_identifier_changes_add_graph_to_changed():
    assert graph_changed(None) is None
    assert graph_changed(["doc:PAN_CARD"]) == ["doc:PAN_CARD"]
    assert set(graph_changed(["field:bank_account"])) == {"field:bank_account", "graph"}
    assert graph_changed(["field:phone", "graph"]).count("graph") == 1


async def test_graph_unavailable_is_staff_review_never_ok():
    [r] = await graph_stage_checks(None, DS, _sub("scenarios/HP"), "run-1")
    assert r.check_id == "graph.unavailable"
    assert r.issue_code is IssueCode.GRAPH_LINK_REVIEW
    assert r.summary == "Relationship graph unavailable — staff to verify links"


async def test_no_identity_is_ok(neo):
    [r] = await graph_stage_checks(neo, DS, {"country": "IN"}, "run-1")
    assert r.check_id == "graph.no_identity" and r.outcome is Outcome.ok
    assert r.summary == "Not enough identity to check links"


# -- against Neo4j (dataset "test") --------------------------------------------------------


async def test_v17_phone_shared_with_approved_seed_needs_staff(neo):
    await seed(neo, DS)
    results = await graph_stage_checks(neo, DS, _sub("eval/V17"), "r-v17")
    [r] = results
    assert r.issue_code is IssueCode.GRAPH_LINK_REVIEW and r.severity == 0.4
    assert "Lotus Office Supplies Pvt Ltd (APPROVED)" in r.summary
    assert decide({x.check_id: x for x in results}).status == "PENDING_STAFF"


async def test_v18_registered_agent_address_is_ok_with_low_weight(neo):
    await seed(neo, DS)
    results = await graph_stage_checks(neo, DS, _sub("eval/V18"), "r-v18")
    assert len(results) == 3  # Bluewave, Orbit, Tarang share the office
    assert all(r.outcome is Outcome.ok and r.severity == 0.1 for r in results)
    assert all(" → Address " in r.summary for r in results)
    assert decide({x.check_id: x for x in results}).status == "APPROVED"


async def test_v19_free_mail_domain_not_a_link(neo):
    await seed(neo, DS)
    [r] = await graph_stage_checks(neo, DS, _sub("eval/V19"), "r-v19")
    assert r.check_id == "graph.no_links"


async def test_e1_links_to_apex_and_self_links_ignored(neo):
    await seed(neo, DS)
    sub = _sub("scenarios/E1")
    key = await upsert_vendor(neo, DS, sub, "r1", "UNDER_REVIEW")
    await upsert_vendor(neo, DS, sub, "r2", "UNDER_REVIEW")  # resubmission: same vendor
    [link] = await shared_links(neo, DS, key)
    assert (link.identifier_label, link.identifier_display) == ("BankAccount", "****4417")
    assert (link.other_name, link.other_status, link.weight) == (
        "Apex Global Traders", "REJECTED", 1.0)


async def test_subgraph_shape_masks_bank(neo):
    await seed(neo, DS)
    key = await upsert_vendor(neo, DS, _sub("scenarios/E1"), "r1", "UNDER_REVIEW")
    g = await subgraph(neo, DS, key)
    assert set(g) == {"nodes", "edges", "paths"}
    by_id = {n["id"]: n for n in g["nodes"]}
    me = by_id[f"v:{key}"]
    assert me["kind"] == "vendor" and me["status"] == "UNDER_REVIEW"
    apex = next(n for n in g["nodes"] if n["display"] == "Apex Global Traders")
    assert apex["kind"] == "vendor" and apex["status"] == "REJECTED"
    bank = next(n for n in g["nodes"] if n["label"] == "BankAccount")
    assert bank["kind"] == "identifier" and bank["display"] == "****4417"
    assert {"source": me["id"], "target": bank["id"], "type": "PAYS_TO"} in g["edges"]
    assert {"source": apex["id"], "target": bank["id"], "type": "PAYS_TO"} in g["edges"]
    assert all(e["source"] in by_id and e["target"] in by_id for e in g["edges"])
    assert g["paths"] == [
        "Meridian Polymers Pvt Ltd → Bank account ****4417 ← Apex Global Traders (REJECTED)"]
    assert "355768444417" not in json.dumps(g)  # raw account number never leaves the server


async def test_subgraph_unknown_vendor_is_empty(neo):
    assert await subgraph(neo, DS, "NOPE|NOBODY") == {"nodes": [], "edges": [], "paths": []}


# -- through the workflow ------------------------------------------------------------------


@pytest.fixture
async def api(pg, neo):
    app = create_app()
    async with app.router.lifespan_context(app):  # seeds demo__test (neo emptied it)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            client.app = app
            yield client


async def _run(api, scenario: str) -> dict:
    resp = await api.post(f"/api/demo/scenarios/{scenario}/run", params={"as_of": AS_OF})
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    await runner.wait_idle(run_id)
    return (await api.get(f"/api/runs/{run_id}")).json()


async def _vendor_status(neo, key: str) -> str | None:
    recs, _, _ = await neo.execute_query(
        "MATCH (v:Vendor {dataset: $ds, key: $key}) RETURN v.status", ds=DEMO_GRAPH, key=key)
    return recs[0][0] if recs else None


async def test_e1_rejected_with_path_and_graph_api(api, neo):
    detail = await _run(api, "E1")
    assert detail["status"] == "REJECTED", detail["checks"]
    [check] = [c for c in detail["checks"].values() if c["outcome"] == "hard_fail"]
    assert check["issue_code"] == "SHARED_BANK_WITH_REJECTED" and check["stage"] == "graph"
    assert "****4417" in check["summary"] and "Apex Global Traders" in check["summary"]
    assert detail["decision"]["reasons"] == [check["check_id"]]
    key = vendor_key(_sub("scenarios/E1"))
    assert await _vendor_status(neo, key) == "REJECTED"  # decision written back to the graph

    resp = await api.get(f"/api/runs/{detail['id']}/graph")
    assert resp.status_code == 200
    g = resp.json()
    assert g["paths"] == [check["summary"]]
    assert {n["id"] for n in g["nodes"]} >= {f"v:{key}"}
    assert "355768444417" not in resp.text
    # The demo graph itself was not touched: tests write only the suffixed dataset.
    recs, _, _ = await neo.execute_query(
        "MATCH (v:Vendor {run_id: $rid}) RETURN collect(v.dataset)", rid=detail["id"])
    assert recs[0][0] == [DEMO_GRAPH]


async def test_graph_api_404_and_503(api):
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await api.get(f"/api/runs/{missing}/graph")).status_code == 404
    api.app.state.driver = None
    assert (await api.get(f"/api/runs/{missing}/graph")).status_code == 503


async def test_graph_api_empty_when_vendor_not_in_graph(api, neo, pg):
    from vte.db import repo

    async with pg.connection() as conn:
        run_id = await repo.create_run(conn, "demo", None, {"legal_name": "Ghost Co Pvt Ltd"},
                                       vendor_key="|GHOST CO")
    resp = await api.get(f"/api/runs/{run_id}/graph")
    assert resp.json() == {"nodes": [], "edges": [], "paths": []}


async def test_e2a_has_no_hard_fail(api):
    detail = await _run(api, "E2A")
    assert detail["status"] == "APPROVED"
    assert not [c for c in detail["checks"].values() if c["outcome"] == "hard_fail"]


async def test_hp_twice_still_approved(api, neo):
    first = await _run(api, "HP")
    second = await _run(api, "HP")
    assert first["status"] == second["status"] == "APPROVED", second["checks"]
    assert "graph.no_links" in second["checks"]
    assert await _vendor_status(neo, vendor_key(_sub("scenarios/HP"))) == "APPROVED"


async def test_graph_down_at_run_time_needs_staff(api, monkeypatch):
    monkeypatch.setattr(nodes, "available_driver", lambda: None)
    detail = await _run(api, "HP")
    assert detail["status"] == "PENDING_STAFF"
    assert detail["checks"]["graph.unavailable"]["issue_code"] == "GRAPH_LINK_REVIEW"


async def test_graph_write_back_failure_does_not_fail_the_run(api, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("neo4j went away")

    monkeypatch.setattr(nodes, "set_vendor_status", boom)
    detail = await _run(api, "HP")
    assert detail["status"] == "APPROVED"


async def test_rerun_supersedes_vanished_links_and_skips_when_unchanged(api, pg):
    from vte.checks.catalog import make_result
    from vte.db import repo
    from vte.models import Stage
    from vte.workflow.state import initial_state

    sub = _sub("scenarios/HP")
    async with pg.connection() as conn:
        run_id = await repo.create_run(conn, "demo", None, sub)
        stale = make_result("graph.phone.deadbeef", Stage.graph, IssueCode.GRAPH_LINK_REVIEW,
                            "old link", "r", [], ["graph"], severity=0.4)
        await repo.save_check(conn, run_id, stale)
        await repo.save_check(conn, run_id, unavailable_check())
    state = {**initial_state(str(run_id), "demo", sub, AS_OF), "attempt": 2}

    await nodes.graph_node({**state, "changed": ["doc:PAN_CARD"]})  # graph not affected
    async with pg.connection() as conn:
        checks = await repo.current_checks(conn, run_id)
    assert set(checks) == {"graph.phone.deadbeef", "graph.unavailable"}
    assert all(c.attempt == 1 for c in checks.values())

    await nodes.graph_node({**state, "changed": ["field:phone"]})  # identifier changed
    async with pg.connection() as conn:
        checks = await repo.current_checks(conn, run_id)
    assert set(checks) == {"graph.phone.deadbeef", "graph.unavailable", "graph.no_links"}
    for cid in ("graph.phone.deadbeef", "graph.unavailable"):  # superseded once readable
        old = checks[cid]
        assert old.outcome is Outcome.ok and old.severity == 0 and old.attempt == 2


async def test_rerun_with_graph_down_keeps_prior_links(api, pg, monkeypatch):
    from vte.checks.catalog import make_result
    from vte.db import repo
    from vte.models import Stage
    from vte.workflow.state import initial_state

    sub = _sub("scenarios/E1")
    async with pg.connection() as conn:
        run_id = await repo.create_run(conn, "demo", None, sub)
        link = make_result("graph.bank_account.deadbeef", Stage.graph,
                           IssueCode.SHARED_BANK_WITH_REJECTED, "E1 → Bank account ****4417 ← "
                           "Apex Global Traders (REJECTED)", "r", [], ["graph"])
        await repo.save_check(conn, run_id, link)
    monkeypatch.setattr(nodes, "available_driver", lambda: None)
    state = {**initial_state(str(run_id), "demo", sub, AS_OF), "attempt": 2,
             "changed": ["field:bank_account"]}
    await nodes.graph_node(state)

    async with pg.connection() as conn:
        checks = await repo.current_checks(conn, run_id)
    assert set(checks) == {"graph.bank_account.deadbeef", "graph.unavailable"}
    assert checks["graph.bank_account.deadbeef"] == link  # untouched: still attempt 1
    assert checks["graph.unavailable"].attempt == 2
    assert decide(checks).status == "REJECTED"


async def test_graph_runs_when_no_prior_graph_checks_even_if_not_changed(api, pg):
    from vte.db import repo
    from vte.workflow.state import initial_state

    sub = _sub("scenarios/HP")
    async with pg.connection() as conn:
        run_id = await repo.create_run(conn, "demo", None, sub)
    state = {**initial_state(str(run_id), "demo", sub, AS_OF), "changed": ["doc:PAN_CARD"]}
    await nodes.graph_node(state)
    async with pg.connection() as conn:
        checks = await repo.current_checks(conn, run_id)
    assert set(checks) == {"graph.no_links"}
