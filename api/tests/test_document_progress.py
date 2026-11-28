"""Per-document progress events emitted by the intake node while it reads documents."""
import httpx
import pytest

from vte.llm.base import LLMUnavailable
from vte.main import create_app
from vte.workflow import nodes, runner

AS_OF = "2026-11-27"
FILE_TYPES = {
    "GST_Certificate.pdf": "GST_CERTIFICATE", "pan_scan.png": "PAN_CARD",
    "cancelled_cheque.pdf": "BANK_PROOF", "electricity_bill.pdf": "ADDRESS_PROOF",
}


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
            "SELECT type, stage, payload FROM run_events WHERE run_id = %s ORDER BY id", (run_id,))
        return [tuple(r) for r in await cur.fetchall()]


async def _run_hp(api) -> str:
    resp = await api.post("/api/demo/scenarios/HP/run", params={"as_of": AS_OF})
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    await runner.wait_idle(run_id)
    return run_id


def _intake_doc_events(events):
    types = [t for t, _, _ in events]
    start, end = types.index("stage_started"), types.index("stage_finished")
    assert events[start][1] == "intake" and events[end][1] == "intake"
    return [(t, s, p) for t, s, p in events[start + 1:end] if t.startswith("document_read")]


async def test_each_document_is_announced_then_reported(api, pg):
    events = await _events(pg, await _run_hp(api))
    doc_events = _intake_doc_events(events)
    assert [t for t, _, _ in doc_events] == ["document_read_started", "document_read"] * 4
    assert all(s == "intake" for _, s, _ in doc_events)
    for i, (started, read) in enumerate(zip(doc_events[0::2], doc_events[1::2]), start=1):
        sp, rp = started[2], read[2]
        assert set(sp) == {"document_id", "filename", "index", "total"}
        assert set(rp) == {"document_id", "filename", "index", "total", "doc_type", "fields_read",
                           "low_confidence", "duration_ms", "note", "replayed", "model"}
        assert (sp["index"], rp["index"], sp["total"], rp["total"]) == (i, i, 4, 4)
        assert sp["document_id"] == rp["document_id"] and sp["filename"] == rp["filename"]
        assert rp["doc_type"] == FILE_TYPES[rp["filename"]]
        assert rp["fields_read"] > 0 and rp["low_confidence"] == 0 and rp["note"] is None
        assert isinstance(rp["duration_ms"], int)
        assert rp["replayed"] is False and rp["model"] is None  # fake reader, cache off
    assert {p["filename"] for _, _, p in doc_events} == set(FILE_TYPES)


async def test_llm_outage_still_reports_each_document_with_a_note(api, pg, monkeypatch):
    class Down:
        async def extract(self, doc):
            raise LLMUnavailable("down")

    monkeypatch.setattr(nodes, "get_provider", lambda **kw: Down())
    events = await _events(pg, await _run_hp(api))
    reads = [p for t, _, p in _intake_doc_events(events) if t == "document_read"]
    assert len(reads) == 4
    assert all(p["note"] == "llm_unavailable" and p["fields_read"] == 0 for p in reads)


async def test_rate_limited_event_carries_seconds_and_reason(api, pg, monkeypatch):
    from vte.llm import load_truth_index
    from vte.llm.fake import FakeProvider

    class Slow(FakeProvider):
        def __init__(self, on_wait):
            super().__init__(load_truth_index())
            self.on_wait = on_wait

        async def extract(self, doc):
            await self.on_wait(4, "rate_limit")
            return await super().extract(doc)

    monkeypatch.setattr(nodes, "get_provider", lambda on_wait=None: Slow(on_wait))
    events = await _events(pg, await _run_hp(api))
    waits = [(s, p) for t, s, p in events if t == "rate_limited"]
    assert len(waits) == 4
    assert all(s == "intake" and p == {"seconds": 4, "reason": "rate_limit"} for s, p in waits)


async def test_unread_address_proof_sends_run_to_staff_not_approved(api, pg, monkeypatch):
    """R30: a weak reader returns the utility bill as UNKNOWN with free-form fields; OCR makes it
    an address proof with nothing read. The run must go to staff review, never auto-approve."""
    from vte.llm import load_truth_index
    from vte.llm.fake import FakeProvider
    from vte.llm.schemas import ExtractedField, Extraction
    from vte.models import DocType

    class Weak(FakeProvider):
        async def extract(self, doc):
            ext = await super().extract(doc)
            if ext.doc_type != DocType.ADDRESS_PROOF:
                return ext
            return Extraction(doc_type=DocType.UNKNOWN, fields={
                "Bill Date": ExtractedField(value="07/11/2026", confidence=0.99)})

    monkeypatch.setattr(nodes, "get_provider",
                        lambda on_wait=None: Weak(load_truth_index()))
    run_id = await _run_hp(api)
    detail = (await api.get(f"/api/runs/{run_id}")).json()
    assert detail["status"] == "PENDING_STAFF"
    check = detail["checks"]["extract.ADDRESS_PROOF"]
    assert check["outcome"] == "staff_review"
    assert check["summary"] == "No fields could be read from the document"
