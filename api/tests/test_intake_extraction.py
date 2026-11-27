import hashlib
import json
import uuid
from pathlib import Path

from vte.checks.intake import (
    best_doc,
    classify_text,
    extract_document,
    extraction_checks,
    intake_checks,
)
from vte.llm.base import LLMUnavailable
from vte.llm.fake import FakeProvider
from vte.llm.schemas import ExtractedField, Extraction
from vte.models import DocType, DocumentRow, IssueCode, Outcome
from vte.ocr import ocr_text

SYNTH = Path(__file__).resolve().parents[1] / "synth_out"
TRUTH = {
    k: Extraction.model_validate(v)
    for k, v in json.loads((SYNTH / "truth_index.json").read_text(encoding="utf-8")).items()
}


def _doc(path: Path, filename: str | None = None) -> DocumentRow:
    data = path.read_bytes()
    mime = "application/pdf" if path.suffix == ".pdf" else "image/png"
    return DocumentRow(
        id=uuid.uuid4(), run_id=uuid.uuid4(), filename=filename or path.name, mime=mime,
        size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), content=data,
        doc_type=None, source="submission", attempt=1,
    )


async def test_doc_type_from_content_not_filename():
    doc = _doc(SYNTH / "scenarios/HP/pan_scan.png", filename="gst.pdf")
    ext = await extract_document(FakeProvider(TRUTH), doc)
    assert ext.doc_type == DocType.PAN_CARD


async def test_ocr_disagreement_downgrades_confidence():
    doc = _doc(SYNTH / "scenarios/HP/pan_scan.png")
    real_name = TRUTH[doc.sha256].fields["name"].value
    fake = FakeProvider({doc.sha256: Extraction(
        doc_type=DocType.PAN_CARD,
        fields={"pan": ExtractedField(value="ZZZZZ9999Z", confidence=0.95),
                "name": ExtractedField(value=real_name, confidence=0.95)})})
    ext = await extract_document(fake, doc)
    assert ext.fields["pan"].confidence <= 0.5
    res = {r.check_id: r for r in extraction_checks({str(doc.id): ext}, {})}
    assert res["extract.PAN_CARD"].issue_code == IssueCode.LOW_CONFIDENCE
    assert res["extract.PAN_CARD"].outcome == Outcome.staff_review


async def test_agreement_keeps_confidence_and_ok():
    doc = _doc(SYNTH / "scenarios/HP/pan_scan.png")
    ext = await extract_document(FakeProvider(TRUTH), doc)
    assert ext.fields["pan"].confidence >= 0.75
    assert extraction_checks({str(doc.id): ext}, {})[0].outcome == Outcome.ok


async def test_unknown_fields_dropped_and_confidence_clamped():
    doc = _doc(SYNTH / "scenarios/HP/pan_scan.png")
    fake = FakeProvider({doc.sha256: Extraction(
        doc_type=DocType.PAN_CARD,
        fields={"bogus": ExtractedField(value="x", confidence=0.9),
                "pan": ExtractedField(value=None, confidence=7)})})
    ext = await extract_document(fake, doc)
    assert "bogus" not in ext.fields
    assert ext.fields["pan"].confidence <= 1


async def test_missing_address_proof_requests_document():
    sub = json.loads((SYNTH / "scenarios/E3/submission.json").read_text(encoding="utf-8"))
    exts = {}
    for name in sub["documents"]:
        d = _doc(SYNTH / "scenarios/E3" / name)
        exts[str(d.id)] = await extract_document(FakeProvider(TRUTH), d)
    res = {r.check_id: r for r in intake_checks(sub, exts)}
    r = res["intake.required.ADDRESS_PROOF"]
    assert r.outcome == Outcome.vendor_action and r.issue_code == IssueCode.DOC_MISSING
    assert "address proof" in r.vendor_text.lower()
    assert res["intake.required.PAN_CARD"].outcome == Outcome.ok


async def test_unknown_document_is_unreadable():
    exts = {"d1": Extraction(doc_type=DocType.UNKNOWN, fields={})}
    res = {r.check_id: r for r in intake_checks({"country": "DE"}, exts)}
    assert res["intake.unreadable.d1"].issue_code == IssueCode.DOC_UNREADABLE
    assert res["intake.required.VAT_CERTIFICATE"].issue_code == IssueCode.DOC_MISSING


def test_best_doc_prefers_latest():
    a = Extraction(doc_type=DocType.PAN_CARD, fields={})
    b = Extraction(doc_type=DocType.PAN_CARD, fields={"pan": ExtractedField(value="x", confidence=1)})
    assert best_doc({"a": a, "b": b}, DocType.PAN_CARD, {})[0] == "b"
    assert best_doc({"a": a}, DocType.VAT_CERTIFICATE, {}) is None


class _Down:
    async def extract(self, doc):
        raise LLMUnavailable("down")


async def test_llm_failure_becomes_staff_review_not_reject():
    exts = {}
    for p in sorted((SYNTH / "scenarios/HP").glob("*.*")):
        if p.name == "submission.json":
            continue
        d = _doc(p)
        exts[str(d.id)] = await extract_document(_Down(), d)
    res = extraction_checks(exts, {})
    assert res and all(r.outcome == Outcome.staff_review for r in res)
    assert all(r.summary == "Document could not be read automatically" for r in res)
    assert not any(r.outcome == Outcome.hard_fail for r in res)


async def test_llm_outage_produces_no_vendor_facing_output():
    exts = {}
    for p in sorted((SYNTH / "scenarios/HP").glob("*.*")):
        if p.name == "submission.json":
            continue
        d = _doc(p)
        exts[str(d.id)] = await extract_document(_Down(), d)
    sub = json.loads((SYNTH / "scenarios/HP/submission.json").read_text(encoding="utf-8"))
    res = intake_checks(sub, exts) + extraction_checks(exts, {})
    assert not any(r.outcome in (Outcome.vendor_action, Outcome.hard_fail) for r in res)


def test_outage_unknown_doc_makes_missing_types_staff_review():
    exts = {"d1": Extraction(doc_type=DocType.UNKNOWN, fields={}, raw_notes="llm_unavailable")}
    res = {r.check_id: r for r in intake_checks({"country": "IN"}, exts)}
    r = res["intake.required.PAN_CARD"]
    assert r.outcome == Outcome.staff_review and r.vendor_text is None
    assert "intake.unreadable.d1" not in res


def test_classifier_not_fooled_by_private_limited_and_gstin():
    text = ("Kerala State Electricity Board  Consumer No 123  Bill Date 01/11/2026\n"
            "Amount Due 1200  Sunrise Private Limited  GSTIN 32BWWCC9409C1ZA")
    assert classify_text(text) == DocType.ADDRESS_PROOF
    assert classify_text("nothing relevant here") == DocType.UNKNOWN


def test_classifier_on_real_hp_documents():
    expect = {"GST_Certificate.pdf": DocType.GST_CERTIFICATE, "pan_scan.png": DocType.PAN_CARD,
              "cancelled_cheque.pdf": DocType.BANK_PROOF,
              "electricity_bill.pdf": DocType.ADDRESS_PROOF}
    for name, dt in expect.items():
        d = _doc(SYNTH / "scenarios/HP" / name)
        assert classify_text(ocr_text(d.content, d.mime)) == dt, name


def test_best_doc_uses_attempts_not_dict_order():
    old = Extraction(doc_type=DocType.PAN_CARD, fields={})
    new = Extraction(doc_type=DocType.PAN_CARD,
                     fields={"pan": ExtractedField(value="x", confidence=1)})
    exts = {"new": new, "old": old}  # reversed order
    assert best_doc(exts, DocType.PAN_CARD, {"old": 1, "new": 2})[0] == "new"
    res = extraction_checks(exts, {"old": 1, "new": 2})
    assert [r.check_id for r in res] == ["extract.PAN_CARD"]


def test_each_unknown_doc_gets_its_own_extract_check():
    u = Extraction(doc_type=DocType.UNKNOWN, fields={})
    res = extraction_checks({"aaaaaaaa-1": u, "bbbbbbbb-2": u}, {})
    assert sorted(r.check_id for r in res) == ["extract.UNKNOWN.aaaaaaaa", "extract.UNKNOWN.bbbbbbbb"]
