"""Pause for the vendor, resume the same run from the portal reply, re-check only what changed."""
import hashlib
import json
from collections import defaultdict
from datetime import date

import httpx
import pytest
from portal_helpers import (
    SCENARIOS as SCENARIO_DIR,
)
from portal_helpers import (
    check_rows,
    detail,
    e3_reply_file,
    events,
    messages,
    reply,
    start,
    token_of,
)

from synth.documents import render, truth_for
from synth.scenarios import BANK, RECENT, SCENARIOS
from synth.vendors import DocSpec
from vte.graphdb.client import graph_dataset
from vte.identity import vendor_key
from vte.llm import load_truth_index
from vte.main import create_app
from vte.workflow import nodes, runner
from vte.workflow import state as wf_state


@pytest.fixture
async def api(pg, neo):  # neo: empties demo__test; the lifespan reseeds it
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


def _attempts(rows: list[tuple[str, int]]) -> dict[str, list[int]]:
    out: dict[str, list[int]] = defaultdict(list)
    for cid, attempt in rows:
        out[cid].append(attempt)
    return out


async def test_e3_pending_then_reply_then_approved_same_run(api, pg):
    run_id = await start(api, "E3")
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_VENDOR", d["checks"]
    vendor = [m for m in d["messages"] if m["audience"] == "vendor"]
    staff = [m for m in d["messages"] if m["audience"] == "staff"]
    assert len(vendor) == 1 and len(staff) == 1
    assert d["portal_url"] and d["portal_url"] in vendor[0]["body"]
    assert vendor[0]["portal_url"] == d["portal_url"]
    assert vendor[0]["source"] in ("llm", "template") and vendor[0]["delivery"] == "console"

    token = await token_of(api, run_id)
    portal = (await api.get(f"/api/portal/{token}")).json()
    assert [(i["kind"], i["doc_type"]) for i in portal["issues"]] == [
        ("document", "ADDRESS_PROOF")]

    resp = await reply(api, token, e3_reply_file())
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(run_id)

    d = await detail(api, run_id)
    assert d["id"] == run_id and d["status"] == "APPROVED", {
        k: c["summary"] for k, c in d["checks"].items() if c["outcome"] != "ok"}
    assert d["portal_url"] is None and d["decided_at"] is not None
    attempts = _attempts(await check_rows(pg, run_id))
    new_doc_id = next(x["id"] for x in d["documents"] if x["source"] == "vendor_reply")
    assert all(a == [1] for cid, a in attempts.items() if cid.startswith("format.")), attempts
    assert {cid for cid, a in attempts.items() if 2 in a} == {
        "intake.required.ADDRESS_PROOF", "extract.ADDRESS_PROOF",
        "consistency.address_proof_age", "consistency.match.address",
        # the reply's new document gets its own metadata check (nothing else re-runs)
        f"integrity.metadata.{new_doc_id}"}, attempts
    assert attempts["intake.required.ADDRESS_PROOF"] == [1, 2]
    assert attempts["consistency.address_proof_age"] == [1, 2]
    assert d["checks"]["intake.required.ADDRESS_PROOF"]["attempt"] == 2
    new_doc = [x for x in d["documents"] if x["source"] == "vendor_reply"]
    assert [(x["attempt"], x["doc_type"]) for x in new_doc] == [(2, "ADDRESS_PROOF")]

    evs = await events(pg, run_id)
    types = [t for t, _, _ in evs]
    for t in ("paused", "vendor_replied", "resumed"):
        assert types.count(t) == 1, (t, types)
    decisions = [i for i, t in enumerate(types) if t == "decision"]
    assert len(decisions) == 2
    assert (types.index("paused") < types.index("vendor_replied") < types.index("resumed")
            < decisions[1])
    assert types.count("run_finished") == 1 and types[-1] == "run_finished"
    assert evs[types.index("paused")][2] == {"waiting_for": "vendor"}
    rechecked = [p for t, _, p in evs[types.index("resumed"):] if t == "check_result"]
    assert rechecked and all(p["attempt"] == 2 and p["rechecked"] is True for p in rechecked)
    first = [p for t, _, p in evs[:types.index("paused")] if t == "check_result"]
    assert all("rechecked" not in p for p in first)

    msgs = await messages(pg, run_id)
    assert [m["audience"] for m in msgs].count("vendor") == 2
    assert "approved" in msgs[-2]["body"].lower() or "approved" in msgs[-1]["body"].lower()


async def test_paused_run_survives_restart(pg, neo):
    """The checkpoint is in Postgres: a fresh app (new graph, runner and pools on the same
    database) resumes a run that was paused by the previous one."""
    app = create_app()
    async with (app.router.lifespan_context(app),
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                  base_url="http://test") as client):
        run_id = await start(client, "E3")
        token = await token_of(client, run_id)
    assert not runner.is_ready()  # the old graph is gone with the old app

    app2 = create_app()
    async with (app2.router.lifespan_context(app2),
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app2),
                                  base_url="http://test") as client):
        resp = await reply(client, token, e3_reply_file())
        assert resp.status_code == 202, resp.text
        await runner.wait_idle(run_id)
        assert (await detail(client, run_id))["status"] == "APPROVED"


async def test_e2b_reply_with_new_bank_fields_rechecks_graph(api, pg, neo):
    run_id = await start(api, "E2B")
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_VENDOR", d["checks"]
    old_account = d["submission"]["bank_account"]
    token = await token_of(api, run_id)
    issues = (await api.get(f"/api/portal/{token}")).json()["issues"]
    doc_issue = next(i for i in issues if i["kind"] == "document")
    assert doc_issue["doc_type"] == "BANK_PROOF"
    assert {i["field"] for i in issues if i["kind"] == "field"} == {
        "account_holder_name", "bank_account", "ifsc"}

    # The vendor opens a company account and sends its cheque.
    new = SCENARIOS["E2B"].model_copy(update={
        "bank_account": "1788742630551", "account_holder_name": "Verma Packaging Pvt Ltd"})
    spec = DocSpec(doc_type=BANK, issued_on=RECENT, layout=0, filename="company_cheque.pdf")
    pdf = render(spec, new)
    sha = hashlib.sha256(pdf).hexdigest()
    truth = load_truth_index()
    truth[sha] = truth_for(spec, new)
    try:
        resp = await reply(
            api, token, {f"doc_{doc_issue['index']}": (spec.filename, pdf, "application/pdf")},
            fields={"bank_account": new.bank_account,
                    "account_holder_name": new.account_holder_name})
        assert resp.status_code == 202, resp.text
        await runner.wait_idle(run_id)
    finally:
        truth.pop(sha, None)

    d = await detail(api, run_id)
    assert d["status"] == "APPROVED", {
        k: c["summary"] for k, c in d["checks"].items() if c["outcome"] != "ok"}
    assert d["submission"]["bank_account"] == new.bank_account
    attempts = _attempts(await check_rows(pg, run_id))
    assert attempts["consistency.account_holder"] == [1, 2]
    assert any(a[-1] == 2 for cid, a in attempts.items() if cid.startswith("graph."))
    assert attempts["format.pan"] == [1]  # PAN untouched: not re-checked

    records, _, _ = await neo.execute_query(
        "MATCH (v:Vendor {dataset: $ds, key: $key})-[:PAYS_TO]->(b:BankAccount) "
        "RETURN b.value AS value",
        ds=graph_dataset("demo"), key=vendor_key(d["submission"]))
    values = [r["value"] for r in records]
    assert len(values) == 1 and new.bank_account in values[0]
    assert old_account not in values[0]


async def test_reference_values_use_full_history(api, pg, monkeypatch):
    seen = []
    real = nodes.compose_vendor_message

    async def spy(provider, decision, checks, portal_url, company_name=None, **kw):
        seen.append((dict(checks) if isinstance(checks, dict) else list(checks), kw))
        return await real(provider, decision, checks, portal_url, company_name, **kw)

    monkeypatch.setattr(nodes, "compose_vendor_message", spy)
    run_id = await start(api, "E3")
    token = await token_of(api, run_id)
    resp = await reply(api, token, {"doc_0": ("empty.pdf", b"", "application/pdf")})
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(run_id)
    assert (await detail(api, run_id))["status"] == "PENDING_VENDOR"

    assert len(seen) == 2
    _, kw = seen[1]
    history = list(kw["history"])
    req = [c.attempt for c in history if c.check_id == "intake.required.ADDRESS_PROOF"]
    assert sorted(req) == [1, 2]  # superseded attempt-1 result included
    assert len(history) > len(seen[1][0])



async def _submit_e3(api, **overrides) -> str:
    """E3 through POST /api/runs (no as_of: the run is not pinned)."""
    folder = SCENARIO_DIR / "E3"
    sub = json.loads((folder / "submission.json").read_text("utf-8"))
    names = sub.pop("documents")
    sub.update(overrides)
    files = [("files", (n, (folder / n).read_bytes(), "application/octet-stream"))
             for n in names]
    resp = await api.post("/api/runs", data={"submission": json.dumps(sub)}, files=files)
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    await runner.wait_idle(run_id)
    return run_id


def _freeze(monkeypatch, day: date) -> None:
    monkeypatch.setattr(wf_state, "today", lambda: day)


async def test_gstin_correction_rekeys_the_vendor_node(api, pg, neo, monkeypatch):
    """R36: a reply that corrects the GSTIN moves the run's vendor node to the new key: one
    node, no link to itself, and runs.vendor_key follows."""
    _freeze(monkeypatch, date(2026, 11, 27))
    good = "32BWWCC9409C1ZA"
    run_id = await _submit_e3(api, gstin="32BWWCC9409C1ZB")  # typo: checksum fails
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_VENDOR"
    token = await token_of(api, run_id)
    issues = (await api.get(f"/api/portal/{token}")).json()["issues"]
    assert any(i["field"] == "gstin" for i in issues)
    slot = next(i for i in issues if i["doc_type"] == "ADDRESS_PROOF")
    resp = await reply(api, token, {f"doc_{slot['index']}": e3_reply_file()["doc_0"]},
                       fields={"gstin": good})
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(run_id)

    d = await detail(api, run_id)
    assert d["status"] == "APPROVED", {
        k: c["summary"] for k, c in d["checks"].items() if c["outcome"] != "ok"}
    new_key = vendor_key(d["submission"])
    assert new_key.startswith(good)
    records, _, _ = await neo.execute_query(
        "MATCH (v:Vendor {dataset: $ds}) WHERE v.run_id = $run RETURN v.key AS key",
        ds=graph_dataset("demo"), run=run_id)
    assert [r["key"] for r in records] == [new_key]
    async with pg.connection() as conn:
        cur = await conn.execute("SELECT vendor_key FROM runs WHERE id = %s", (run_id,))
        assert (await cur.fetchone())[0] == new_key
    links = [c for k, c in d["checks"].items() if k.startswith("graph.") and c["outcome"] != "ok"]
    assert links == []
    gst = [r for r in (await neo.execute_query(
        "MATCH (:Vendor {dataset: $ds, key: $k})-[:HAS_GSTIN]->(g) RETURN g.value AS v",
        ds=graph_dataset("demo"), k=new_key))[0]]
    assert [r["v"] for r in gst] == [good]


async def test_unpinned_recheck_uses_the_reply_date(api, pg, monkeypatch):
    """R37: an unpinned run judges the reply's documents on the day they arrive. E3's reply
    bill is dated 18/11/2026, after this run started on 13/11."""
    _freeze(monkeypatch, date(2026, 11, 13))
    run_id = await _submit_e3(api)
    assert (await detail(api, run_id))["status"] == "PENDING_VENDOR"
    _freeze(monkeypatch, date(2026, 11, 20))
    token = await token_of(api, run_id)
    assert (await reply(api, token, e3_reply_file())).status_code == 202
    await runner.wait_idle(run_id)
    d = await detail(api, run_id)
    assert d["status"] == "APPROVED", d["checks"]["consistency.address_proof_age"]["summary"]


async def test_pinned_as_of_never_moves(api, pg, monkeypatch):
    _freeze(monkeypatch, date(2026, 11, 20))
    resp = await api.post("/api/demo/scenarios/E3/run", params={"as_of": "2026-11-13"})
    run_id = resp.json()["run_id"]
    await runner.wait_idle(run_id)
    token = await token_of(api, run_id)
    assert (await reply(api, token, e3_reply_file())).status_code == 202
    await runner.wait_idle(run_id)
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_STAFF"  # judged against the pinned 13/11: "future" date
    assert "future" in d["checks"]["consistency.address_proof_age"]["summary"]
