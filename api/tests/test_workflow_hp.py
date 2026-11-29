"""Workflow + run/demo APIs, end to end through the ASGI app with its lifespan running."""
import json
from pathlib import Path

import httpx
import pytest

from vte.identity import vendor_key
from vte.main import create_app
from vte.routes import runs
from vte.routes.uploads import MAX_FILES, MAX_REQUEST_BYTES
from vte.workflow import nodes, runner
from vte.workflow.nodes import should_run, stage_outcome

HP = Path(__file__).resolve().parent.parent / "synth_out" / "scenarios" / "HP"
AS_OF = "2026-11-27"  # synth build date: HP's address proof is fresh on this day
STAGES = ["intake", "extraction", "format", "consistency", "integrity", "sanctions", "graph",
          "decision"]


@pytest.fixture
async def api(pg, neo):  # neo: empties demo__test; the lifespan reseeds it
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


async def _events(pg, run_id: str) -> list[tuple[str, str | None, dict]]:
    async with pg.connection() as conn:
        cur = await conn.execute(
            "SELECT type, stage, payload FROM run_events WHERE run_id = %s ORDER BY id", (run_id,)
        )
        return [tuple(r) for r in await cur.fetchall()]


async def _run_count(pg) -> int:
    async with pg.connection() as conn:
        return (await (await conn.execute("SELECT count(*) FROM runs")).fetchone())[0]


# -- pure helpers --------------------------------------------------------------------------


def test_should_run_only_when_dependencies_changed():
    assert should_run(["doc:PAN_CARD"], None)
    assert should_run(["doc:PAN_CARD", "field:pan"], ["field:pan"])
    assert not should_run(["doc:PAN_CARD"], ["doc:BANK_PROOF", "graph"])
    assert not should_run(["field:pan"], [])


def test_stage_outcome_is_worst_status_with_one_line_summary():
    from vte.checks.catalog import make_result
    from vte.models import IssueCode, Stage

    ok = make_result("a", Stage.format, None, "fine", "r", [], [])
    review = make_result("b", Stage.format, IssueCode.LOW_CONFIDENCE, "hmm", "r", [], [])
    vendor = make_result("c", Stage.format, IssueCode.FIELD_INVALID, "bad", "r", [], [],
                         vendor_text="Please fix it.")
    assert stage_outcome([ok, ok]) == ("pass", "2 checks passed")
    assert stage_outcome([ok, review]) == ("warn", "1 needs staff review")
    assert stage_outcome([vendor, review, ok]) == (
        "fail", "1 needs vendor action, 1 needs staff review")


def test_vendor_key_normalises_tax_id_and_company_name():
    a = vendor_key({"gstin": " 27bsics4822j1z1", "legal_name": "Sahyadri Spices Pvt. Ltd."})
    b = vendor_key({"gstin": "27BSICS4822J1Z1", "legal_name": "SAHYADRI SPICES PRIVATE LIMITED"})
    assert a == b == "27BSICS4822J1Z1|SAHYADRI SPICES"
    assert vendor_key({"vat_number": "DE 123456789", "legal_name": "Acme GmbH"}).startswith(
        "DE123456789|")
    assert vendor_key({"legal_name": "Acme Pvt Ltd"}) == "|ACME"
    assert vendor_key({}) is None
    assert vendor_key({"gstin": " ", "legal_name": "Pvt Ltd"}) is None  # both parts empty


# -- end to end ----------------------------------------------------------------------------


async def test_hp_ends_approved_with_all_checks(api, pg):
    resp = await api.post("/api/demo/scenarios/HP/run", params={"as_of": AS_OF})
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    await runner.wait_idle(run_id)

    detail = (await api.get(f"/api/runs/{run_id}")).json()
    assert detail["status"] == "APPROVED", detail
    assert detail["dataset"] == "demo" and detail["scenario_id"] == "HP"
    assert detail["decided_at"] is not None and detail["pending_since"] is None
    checks = detail["checks"]
    assert {c["stage"] for c in checks.values()} == {"intake", "extraction", "format",
                                                     "consistency", "integrity", "sanctions",
                                                     "graph"}
    assert all(c["outcome"] == "ok" for c in checks.values()), {
        k: c["summary"] for k, c in checks.items() if c["outcome"] != "ok"}
    assert detail["decision"]["status"] == "APPROVED" and detail["risk_score"] == 0
    assert "documents" not in detail["submission"]
    assert sorted(d["doc_type"] for d in detail["documents"]) == [
        "ADDRESS_PROOF", "BANK_PROOF", "GST_CERTIFICATE", "PAN_CARD"]

    events = await _events(pg, run_id)
    skeleton = [(t, s) for t, s, _ in events
                if t != "check_result" and not t.startswith("document_read")]
    expected = [("run_started", None)]
    for stage in STAGES:
        expected.append(("stage_started", stage))
        if stage == "decision":
            expected.append(("decision", "decision"))
        expected.append(("stage_finished", stage))
    expected += [("stage_started", "communication"), ("message_sent", "communication"),
                 ("stage_finished", "communication"), ("run_finished", None)]
    assert skeleton == expected

    check_events = [p for t, _, p in events if t == "check_result"]
    assert sorted(p["check_id"] for p in check_events) == sorted(checks)
    assert all(p["attempt"] == 1 for p in check_events)
    finished = {s: p for t, s, p in events if t == "stage_finished"}
    assert finished["format"]["status"] == "pass"
    assert finished["format"]["summary"].endswith("checks passed")
    assert all(isinstance(p["duration_ms"], int) for p in finished.values())
    assert events[-1][2] == {"status": "APPROVED"}


@pytest.mark.parametrize("scenario, expected", [
    ("HP", "APPROVED"), ("E1", "REJECTED"), ("E2A", "APPROVED"), ("E2B", "PENDING_VENDOR"),
    ("E3", "PENDING_VENDOR"), ("E4", "REJECTED"),
])
async def test_demo_scenario_first_decision_matches_ground_truth(api, pg, scenario, expected):
    resp = await api.post(f"/api/demo/scenarios/{scenario}/run", params={"as_of": AS_OF})
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    await runner.wait_idle(run_id)

    detail = (await api.get(f"/api/runs/{run_id}")).json()
    assert detail["status"] == expected, {
        k: c["summary"] for k, c in detail["checks"].items() if c["outcome"] != "ok"}


async def test_run_list_and_document_download(api, pg):
    run_id = (await api.post("/api/demo/scenarios/HP/run", params={"as_of": AS_OF})).json()[
        "run_id"]
    await runner.wait_idle(run_id)

    listed = (await api.get("/api/runs", params={"status": "APPROVED", "q": "sahyadri"})).json()
    assert [r["id"] for r in listed] == [run_id]
    assert (await api.get("/api/runs", params={"status": "REJECTED"})).json() == []
    assert (await api.get("/api/runs", params={"status": "NOPE"})).status_code == 422

    detail = (await api.get(f"/api/runs/{run_id}")).json()
    pan = next(d for d in detail["documents"] if d["filename"] == "pan_scan.png")
    resp = await api.get(f"/api/runs/{run_id}/documents/{pan['id']}")
    assert resp.status_code == 200
    assert resp.content == (HP / "pan_scan.png").read_bytes()
    assert resp.headers["content-type"] == "image/png"
    assert resp.headers["content-disposition"].startswith('inline; filename="pan_scan.png"')

    missing = "00000000-0000-0000-0000-000000000000"
    assert (await api.get(f"/api/runs/{missing}")).status_code == 404
    assert (await api.get(f"/api/runs/{run_id}/documents/{missing}")).status_code == 404


async def test_post_runs_stores_files_with_sniffed_mime_and_runs(api, pg):
    sub = json.loads((HP / "submission.json").read_text("utf-8"))
    names = sub.pop("documents")
    files = [("files", (n, (HP / n).read_bytes(), "application/octet-stream")) for n in names]
    resp = await api.post("/api/runs", data={"submission": json.dumps(sub)}, files=files)
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    await runner.wait_idle(run_id)

    detail = (await api.get(f"/api/runs/{run_id}")).json()
    assert detail["dataset"] == "demo" and detail["scenario_id"] is None
    assert {d["filename"]: d["mime"] for d in detail["documents"]} == {
        "GST_Certificate.pdf": "application/pdf", "pan_scan.png": "image/png",
        "cancelled_cheque.pdf": "application/pdf", "electricity_bill.pdf": "application/pdf"}
    assert detail["status"] not in ("RUNNING", "QUEUED", "ERROR")
    assert (await _events(pg, run_id))[-1][0] == "run_finished"


async def test_upload_rejects_large_or_wrong_type(api, pg):
    sub = json.dumps({"country": "IN", "legal_name": "X Pvt Ltd"})
    big = b"%PDF-1.4\n" + b"0" * (11 * 1024 * 1024)
    resp = await api.post("/api/runs", data={"submission": sub},
                          files=[("files", ("big.pdf", big, "application/pdf"))])
    assert resp.status_code == 422
    assert "big.pdf" in resp.json()["detail"] and "10 MB" in resp.json()["detail"]

    docx = b"PK\x03\x04" + b"\x00" * 100
    resp = await api.post("/api/runs", data={"submission": sub}, files=[(
        "files", ("letter.docx", docx, "application/pdf"))])  # lying content-type
    assert resp.status_code == 422
    assert "letter.docx" in resp.json()["detail"]

    ok = [("files", ("pan.png", (HP / "pan_scan.png").read_bytes(), "image/png"))]
    assert (await api.post("/api/runs", data={"submission": "not json"}, files=ok)
            ).status_code == 422
    assert (await api.post("/api/runs", data={"submission": "[1]"}, files=ok)).status_code == 422
    assert await _run_count(pg) == 0


async def test_demo_scenarios_listed_and_unknown_is_404(api, pg):
    scenarios = (await api.get("/api/demo/scenarios")).json()
    assert [s["id"] for s in scenarios] == ["HP", "E1", "E2A", "E2B", "E3", "E4"]
    assert all(s["title"] and s["description"] for s in scenarios)
    assert (await api.post("/api/demo/scenarios/NOPE/run")).status_code == 404
    assert (await api.post("/api/demo/scenarios/HP/run", params={"as_of": "soon"})
            ).status_code == 422
    assert await _run_count(pg) == 0


async def test_stage_exception_marks_run_error(api, pg, monkeypatch):
    def boom(submission):
        raise RuntimeError("format exploded")

    monkeypatch.setattr(nodes, "format_checks", boom)
    run_id = (await api.post("/api/demo/scenarios/HP/run", params={"as_of": AS_OF})).json()[
        "run_id"]
    await runner.wait_idle(run_id)

    assert (await api.get(f"/api/runs/{run_id}")).json()["status"] == "ERROR"
    events = await _events(pg, run_id)
    assert ("error", "format", {"message": "format exploded"}) in events
    assert events[-1] == ("run_finished", None, {"status": "ERROR"})
    assert not any(t == "decision" for t, _, _ in events)
    finished = [(s, p) for t, s, p in events if t == "stage_finished"]
    assert [s for s, _ in finished] == ["intake", "extraction", "format"]
    payload = finished[-1][1]
    assert payload["status"] == "fail" and payload["summary"] == "Stage failed"
    assert isinstance(payload["duration_ms"], int)


async def test_failure_after_decision_keeps_decided_status(api, pg, monkeypatch):
    def boom(status, n):
        raise RuntimeError("summary exploded")

    monkeypatch.setattr(nodes, "_decision_summary", boom)  # runs after the decision commits
    run_id = (await api.post("/api/demo/scenarios/HP/run", params={"as_of": AS_OF})).json()[
        "run_id"]
    await runner.wait_idle(run_id)

    assert (await api.get(f"/api/runs/{run_id}")).json()["status"] == "APPROVED"
    events = await _events(pg, run_id)
    assert not any(t == "error" for t, _, _ in events)
    assert events[-1] == ("run_finished", None, {"status": "APPROVED"})


async def test_oversize_content_length_is_413_before_the_handler(api, pg, monkeypatch):
    called = []
    monkeypatch.setattr(runs, "pool_or_503", lambda request: called.append(1))
    body = b'--b\r\nContent-Disposition: form-data; name="submission"\r\n\r\n{}\r\n--b--\r\n'
    resp = await api.post("/api/runs", content=body, headers={
        "Content-Type": "multipart/form-data; boundary=b",
        "Content-Length": str(MAX_REQUEST_BYTES + 1)})
    assert resp.status_code == 413
    assert called == [] and await _run_count(pg) == 0


async def test_streamed_body_over_the_cap_is_413(api, pg, monkeypatch):
    called = []
    monkeypatch.setattr(runs, "pool_or_503", lambda request: called.append(1))
    chunk = bytes(1024 * 1024)

    async def chunks():  # no Content-Length: sent chunked, counted as it streams
        yield (b'--b\r\nContent-Disposition: form-data; name="files"; filename="a.pdf"\r\n'
               b"Content-Type: application/pdf\r\n\r\n%PDF-")
        for _ in range(MAX_REQUEST_BYTES // len(chunk) + 2):
            yield chunk

    resp = await api.post("/api/runs", content=chunks(),
                          headers={"Content-Type": "multipart/form-data; boundary=b"})
    assert resp.status_code == 413
    assert called == [] and await _run_count(pg) == 0


async def test_more_than_ten_files_is_422(api, pg):
    png = (HP / "pan_scan.png").read_bytes()
    files = [("files", (f"p{i}.png", png, "image/png")) for i in range(MAX_FILES + 1)]
    resp = await api.post("/api/runs", data={"submission": "{}"}, files=files)
    assert resp.status_code == 422
    assert f"at most {MAX_FILES}" in resp.json()["detail"]
    assert await _run_count(pg) == 0
