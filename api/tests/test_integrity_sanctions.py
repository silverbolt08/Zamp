"""Phase 6: document integrity signals and UN + MHA UAPA watchlist screening.

Unit tests on the check functions, then the real workflow (fake reader) on the scenarios the
ground truth names: E4 REJECTED (registry GSTIN mismatch + edited certificate), V22 PENDING_STAFF
(edited bank letter only), V09 REJECTED (vendor name is a UN entity), V10 PENDING_STAFF
(signatory near-matches an MHA UAPA individual).
"""
import io
import json
import time
from pathlib import Path

import httpx
import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from vte.checks.integrity import integrity_checks, metadata_signals
from vte.checks.sanctions import HIT_AT, POSSIBLE_AT, get_index, sanctions_checks
from vte.llm.schemas import ExtractedField, Extraction
from vte.main import create_app
from vte.messages import leaks, reference_values, template_message
from vte.models import DocType, DocumentRow, Outcome
from vte.routes.runs import create_and_start
from vte.routes.uploads import validate_upload
from vte.workflow import runner

SYNTH = Path(__file__).resolve().parent.parent / "synth_out"
AS_OF = "2026-11-27"
MIME = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg"}


def _sub(folder: str) -> dict:
    return json.loads((SYNTH / folder / "submission.json").read_text("utf-8"))


def _file(folder: str, name: str) -> tuple[bytes, str]:
    p = SYNTH / folder / name
    return p.read_bytes(), MIME[p.suffix.lower()]


# -- metadata signals ---------------------------------------------------------------------------


def test_edited_pdf_is_flagged_and_clean_pdf_is_not():
    reasons = metadata_signals(*_file("scenarios/E4", "GST_Certificate.pdf"))
    assert any("Photoshop" in r for r in reasons)
    assert any("30 days after it was created" in r for r in reasons)
    for name in _sub("scenarios/HP")["documents"]:
        assert metadata_signals(*_file("scenarios/HP", name)) == [], name


def test_png_software_tag_is_flagged():
    buf = io.BytesIO()
    info = PngInfo()
    info.add_text("Software", "GIMP 2.10")
    Image.new("RGB", (8, 8), "white").save(buf, format="PNG", pnginfo=info)
    assert metadata_signals(buf.getvalue(), "image/png") == ["image saved with “GIMP 2.10”"]


def test_unreadable_file_is_not_a_signal():
    assert metadata_signals(b"", "application/pdf") == []
    assert metadata_signals(b"not a pdf", "application/pdf") == []


def _doc(name: str, content: bytes, mime: str) -> DocumentRow:
    from uuid import uuid4
    return DocumentRow(id=uuid4(), run_id=uuid4(), filename=name, mime=mime,
                       size_bytes=len(content), sha256="x", content=content,
                       doc_type=None, source="submission", attempt=1)


def _gst_ext(gstin: str, conf: float = 0.95) -> Extraction:
    return Extraction(doc_type=DocType.GST_CERTIFICATE,
                      fields={"gstin": ExtractedField(value=gstin, confidence=conf)})


def test_registry_gstin_mismatch_is_hard_fail_with_staff_only_evidence():
    sub = _sub("scenarios/E4")
    doc = _doc("GST_Certificate.pdf", *_file("scenarios/E4", "GST_Certificate.pdf"))
    checks = {c.check_id: c for c in integrity_checks(
        sub, [doc], {str(doc.id): _gst_ext(sub["gstin"])}, {str(doc.id): 1})}
    reg = checks["integrity.registry_gstin"]
    assert reg.issue_code.value == "REGISTRY_GSTIN_MISMATCH" and reg.outcome is Outcome.hard_fail
    ev = reg.evidence[0]
    assert ev.extracted_value == sub["gstin"] and ev.reference_value
    assert ev.reference_value != sub["gstin"] and reg.vendor_text is None
    meta = checks[f"integrity.metadata.{doc.id}"]
    assert meta.issue_code.value == "EDIT_METADATA" and meta.outcome is Outcome.staff_review


def test_low_confidence_certificate_gstin_is_skipped():
    sub = _sub("scenarios/E4")
    doc = _doc("GST_Certificate.pdf", *_file("scenarios/E4", "GST_Certificate.pdf"))
    checks = {c.check_id: c for c in integrity_checks(
        sub, [doc], {str(doc.id): _gst_ext(sub["gstin"], 0.5)}, {str(doc.id): 1})}
    assert checks["integrity.registry_gstin"].issue_code is None


def test_e4_vendor_message_leaks_nothing():
    sub = _sub("scenarios/E4")
    doc = _doc("GST_Certificate.pdf", *_file("scenarios/E4", "GST_Certificate.pdf"))
    checks = integrity_checks(sub, [doc], {str(doc.id): _gst_ext(sub["gstin"])},
                              {str(doc.id): 1})
    refs = reference_values(checks)
    assert refs  # the registry GSTIN is a reference value
    msg = template_message("REJECTED", checks, None, company_name=sub["company_name"])
    text = msg.subject + "\n" + msg.body
    assert leaks(text, refs, sub["company_name"]) == []
    assert sub["gstin"] not in text and "GSTIN" not in text


# -- watchlist screening -------------------------------------------------------------------------


def test_v09_vendor_name_is_a_hit_and_v10_signatory_is_possible():
    v09 = {c.check_id: c for c in sanctions_checks(_sub("eval/V09"))}
    assert v09["sanctions.vendor"].issue_code.value == "SANCTIONS_HIT"
    assert v09["sanctions.vendor"].outcome is Outcome.hard_fail
    assert "UN Consolidated List" in v09["sanctions.vendor"].evidence[0].reference_value
    v10 = {c.check_id: c for c in sanctions_checks(_sub("eval/V10"))}
    sig = v10["sanctions.signatory"]
    assert sig.issue_code.value == "SANCTIONS_POSSIBLE" and sig.outcome is Outcome.staff_review
    assert "MHA UAPA" in sig.evidence[0].reference_value
    assert POSSIBLE_AT <= round(sig.evidence[0].confidence * 100) < HIT_AT
    assert v10["sanctions.vendor"].issue_code is None


@pytest.mark.parametrize("folder", ["scenarios/HP", "scenarios/E2A", "scenarios/E1",
                                    "scenarios/E4"])
def test_clean_vendors_are_not_flagged(folder):
    assert all(c.issue_code is None for c in sanctions_checks(_sub(folder)))


def test_screening_is_fast():
    idx = get_index()
    t0 = time.perf_counter()
    idx.screen("Sahyadri Agro Foods Pvt Ltd")
    assert time.perf_counter() - t0 < 0.2


def test_screening_ignores_word_order_and_case():
    m = get_index().screen("trading house congomet")
    assert m and m[0].score >= HIT_AT


# -- through the workflow ---------------------------------------------------------------------


@pytest.fixture
async def api(pg, neo):
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            client.app = app
            yield client


async def _run(api, folder: str) -> dict:
    sub = _sub(folder)
    names = sub.pop("documents")
    uploads = [validate_upload(n, (SYNTH / folder / n).read_bytes()) for n in names]
    run_id = await create_and_start(api.app.state.pool, sub, uploads, as_of=AS_OF)
    await runner.wait_idle(run_id)
    return (await api.get(f"/api/runs/{run_id}")).json()


def _codes(d: dict) -> set[str]:
    return {c["issue_code"] for c in d["checks"].values() if c["issue_code"]}


@pytest.mark.parametrize("folder, status, codes", [
    ("scenarios/E4", "REJECTED", {"REGISTRY_GSTIN_MISMATCH", "EDIT_METADATA"}),
    ("eval/V22", "PENDING_STAFF", {"EDIT_METADATA"}),
    ("eval/V09", "REJECTED", {"SANCTIONS_HIT"}),
    ("eval/V10", "PENDING_STAFF", {"SANCTIONS_POSSIBLE"}),
])
async def test_ground_truth_through_the_workflow(api, pg, folder, status, codes):
    d = await _run(api, folder)
    assert d["status"] == status, {k: c["summary"] for k, c in d["checks"].items()
                                   if c["outcome"] != "ok"}
    assert _codes(d) == codes
    vendor = [m for m in d["messages"] if m["audience"] == "vendor"]
    refs = {e["reference_value"] for c in d["checks"].values() for e in c["evidence"]
            if e["reference_value"] and e["reference_value"].lower() not in
            {"active", "cancelled", "suspended", "inactive"}}
    for m in vendor:
        text = m["subject"] + "\n" + m["body"]
        assert leaks(text, refs, d["submission"].get("company_name")) == [], text
