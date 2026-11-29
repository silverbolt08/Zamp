import hashlib
import json
import uuid
from pathlib import Path

import pytest

from vte.checks.intake import (
    best_doc,
    classify_text,
    extract_document,
    extraction_checks,
    intake_checks,
)
from vte.llm.base import LLMUnavailable
from vte.llm.fake import FakeProvider
from vte.llm.schemas import KEY_FIELDS_BY_TYPE, ExtractedField, Extraction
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


# -- R30/R31: a reading with nothing (or no key field) to check goes to staff review --------

def _f(value):
    return ExtractedField(value=value, confidence=0.95)


FULL = {
    DocType.GST_CERTIFICATE: {"gstin": "27BSICS4822J1Z1", "legal_name": "Sahyadri Spices Pvt Ltd",
                              "address": "Gat No 112, Pune", "pincode": "410501"},
    DocType.PAN_CARD: {"pan": "BSICS4822J", "name": "Sahyadri Spices Pvt Ltd"},
    DocType.BANK_PROOF: {"account_holder_name": "Sahyadri Spices Pvt Ltd",
                         "account_number": "123456789012", "ifsc": "KMBL0ZPRFK3"},
    DocType.ADDRESS_PROOF: {"name": "Sahyadri Spices Pvt Ltd", "address": "Gat No 112, Pune",
                            "pincode": "410501", "document_date": "07/11/2026"},
    DocType.VAT_CERTIFICATE: {"vat_number": "DE123456789", "legal_name": "Acme GmbH",
                              "country": "DE"},
}


def _check(dt, values, country="IN"):
    ext = Extraction(doc_type=dt, fields={k: _f(v) for k, v in values.items()})
    [res] = extraction_checks({"d1": ext}, {}, country)
    return res


@pytest.mark.parametrize("dt", list(FULL))
def test_full_reading_is_ok(dt):
    country = "DE" if dt == DocType.VAT_CERTIFICATE else "IN"
    res = _check(dt, FULL[dt], country)
    assert res.outcome == Outcome.ok and res.summary == "All fields read with confidence"


@pytest.mark.parametrize("dt", list(FULL))
def test_zero_field_reading_goes_to_staff_review(dt):
    res = _check(dt, {"name": None})  # a field present but empty counts as not read
    assert res.outcome == Outcome.staff_review and res.issue_code == IssueCode.LOW_CONFIDENCE
    assert res.summary == "No fields could be read from the document"
    assert _check(dt, {}).summary == "No fields could be read from the document"


@pytest.mark.parametrize("dt, field, label", [
    (DocType.GST_CERTIFICATE, "gstin", "GSTIN"),
    (DocType.GST_CERTIFICATE, "legal_name", "legal name"),
    (DocType.PAN_CARD, "pan", "PAN"),
    (DocType.PAN_CARD, "name", "name"),
    (DocType.BANK_PROOF, "account_holder_name", "account holder name"),
    (DocType.BANK_PROOF, "account_number", "account number"),
    (DocType.BANK_PROOF, "ifsc", "IFSC code"),
    (DocType.ADDRESS_PROOF, "name", "name"),
    (DocType.ADDRESS_PROOF, "address", "address"),
    (DocType.ADDRESS_PROOF, "document_date", "document date"),
    (DocType.VAT_CERTIFICATE, "vat_number", "VAT number"),
    (DocType.VAT_CERTIFICATE, "legal_name", "legal name"),
])
def test_missing_key_field_names_it_in_plain_words(dt, field, label):
    values = {**FULL[dt], field: "   "}  # blank counts as unread
    res = _check(dt, values, "DE" if dt == DocType.VAT_CERTIFICATE else "IN")
    assert res.outcome == Outcome.staff_review and res.issue_code == IssueCode.LOW_CONFIDENCE
    assert res.summary == f"Could not read: {label}"
    assert [e.field for e in res.evidence] == [field]


def test_key_field_table_covers_every_document_type():
    assert set(KEY_FIELDS_BY_TYPE) == set(FULL)


def test_bank_account_fields_follow_the_vendor_country():
    eu = {"account_holder_name": "Acme GmbH", "iban": "DE89370400440532013000"}
    assert _check(DocType.BANK_PROOF, eu, "DE").outcome == Outcome.ok
    assert _check(DocType.BANK_PROOF, eu, "IN").summary == (
        "Could not read: account number, IFSC code")
    no_iban = {"account_holder_name": "Acme GmbH", "account_number": "123", "ifsc": "X"}
    assert _check(DocType.BANK_PROOF, no_iban, "DE").summary == "Could not read: IBAN"
    # No country known: either an Indian account (number + IFSC) or an IBAN will do.
    assert _check(DocType.BANK_PROOF, eu, None).outcome == Outcome.ok
    assert _check(DocType.BANK_PROOF, FULL[DocType.BANK_PROOF], None).outcome == Outcome.ok
    half = {"account_holder_name": "X", "account_number": "123"}
    assert _check(DocType.BANK_PROOF, half, None).summary == "Could not read: IFSC code"


def test_missing_and_low_confidence_are_one_staff_review_result():
    ext = Extraction(doc_type=DocType.PAN_CARD,
                     fields={"pan": ExtractedField(value="BSICS4822J", confidence=0.4)})
    [res] = extraction_checks({"d1": ext}, {}, "IN")
    assert res.outcome == Outcome.staff_review
    assert res.summary == "Could not read: name; Low confidence on: PAN"
    assert [(e.field, e.confidence) for e in res.evidence] == [("name", None), ("pan", 0.4)]


async def test_reading_reclassified_by_ocr_with_no_fields_goes_to_staff_review():
    """The backup model reads a utility bill as UNKNOWN with free-form field names; OCR
    reclassifies it as an address proof and every field is dropped. It must not pass."""
    doc = _doc(SYNTH / "scenarios/HP/electricity_bill.pdf")
    lite = FakeProvider({doc.sha256: Extraction(doc_type=DocType.UNKNOWN, fields={
        "Consumer No.": _f("449047144417"), "Bill Date": _f("07/11/2026")})})
    ext = await extract_document(lite, doc)
    assert ext.doc_type == DocType.ADDRESS_PROOF and ext.fields == {}
    [res] = extraction_checks({str(doc.id): ext}, {}, "IN")
    assert res.outcome == Outcome.staff_review and res.issue_code == IssueCode.LOW_CONFIDENCE
    assert res.summary == "No fields could be read from the document"


async def test_unopenable_files_are_unknown_without_a_model_call():
    """Review Focus 1: an empty file, a password-protected PDF and a broken image are never
    sent to the model; intake asks the vendor for a readable copy (DOC_UNREADABLE)."""
    import io as _io

    from pypdf import PdfReader, PdfWriter

    class Boom:
        async def extract(self, doc):
            raise AssertionError("model must not be called")

    src = SYNTH / "scenarios/HP/GST_Certificate.pdf"
    w = PdfWriter()
    for page in PdfReader(src).pages:
        w.add_page(page)
    w.encrypt("secret")
    buf = _io.BytesIO()
    w.write(buf)
    for content, mime in ((b"", "application/pdf"), (buf.getvalue(), "application/pdf"),
                          (b"\x89PNG\r\n\x1a\nbroken", "image/png")):
        doc = DocumentRow(id=uuid.uuid4(), run_id=uuid.uuid4(), filename="f", mime=mime,
                          size_bytes=len(content), sha256=hashlib.sha256(content).hexdigest(),
                          content=content, doc_type=None, source="vendor_reply", attempt=2)
        ext = await extract_document(Boom(), doc)
        assert ext.doc_type == DocType.UNKNOWN and ext.fields == {}
        checks = intake_checks({"country": "IN"}, {str(doc.id): ext})
        assert any(c.issue_code == IssueCode.DOC_UNREADABLE for c in checks)
