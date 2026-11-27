"""Intake and extraction stages: LLM reads, Tesseract confirms, rules decide.

A field the OCR cannot confirm is downgraded to staff review, never rejected.
"""
from __future__ import annotations

import asyncio

from vte.checks.catalog import make_result
from vte.checks.formats import norm_id
from vte.llm.base import LLMProvider, LLMUnavailable
from vte.llm.schemas import FIELDS_BY_TYPE, DocumentInput, ExtractedField, Extraction
from vte.models import CheckResult, DocType, DocumentRow, Evidence, IssueCode, Stage
from vte.ocr import ocr_text, value_in_text

CONFIDENCE_THRESHOLD = 0.75
_ID_FIELDS = {"gstin", "pan", "ifsc", "account_number", "iban", "vat_number", "pincode"}

_KEYWORDS: list[tuple[DocType, tuple[str, ...]]] = [
    (DocType.GST_CERTIFICATE, ("GOODS AND SERVICES TAX", "GSTIN")),
    (DocType.PAN_CARD, ("INCOME TAX DEPARTMENT", "PERMANENT ACCOUNT NUMBER")),
    (DocType.BANK_PROOF, ("IFSC", "IBAN", "CANCELLED")),
    (DocType.VAT_CERTIFICATE, ("VAT", "UMSATZSTEUER", "TVA", "BTW")),
    (DocType.ADDRESS_PROOF, ("ELECTRICITY", "UTILITY", "BILL", "WATER", "BROADBAND", "BILLING")),
]
_INDIA = [DocType.GST_CERTIFICATE, DocType.PAN_CARD, DocType.BANK_PROOF, DocType.ADDRESS_PROOF]
_EU = [DocType.VAT_CERTIFICATE, DocType.BANK_PROOF, DocType.ADDRESS_PROOF]
_REQUEST_TEXT = {
    DocType.GST_CERTIFICATE: "GST registration certificate (Form GST REG-06)",
    DocType.PAN_CARD: "PAN card of the company",
    DocType.BANK_PROOF: "cancelled cheque or bank letter for the company's account",
    DocType.ADDRESS_PROOF: "address proof dated within the last 90 days (e.g. utility bill)",
    DocType.VAT_CERTIFICATE: "VAT registration certificate",
}


def _classify(ocr: str) -> DocType:
    up = ocr.upper()
    for dt, words in _KEYWORDS:
        if any(w in up for w in words):
            return dt
    return DocType.UNKNOWN


async def extract_document(provider: LLMProvider, doc: DocumentRow) -> Extraction:
    try:
        ext = await provider.extract(
            DocumentInput(sha256=doc.sha256, mime=doc.mime, content=doc.content)
        )
    except LLMUnavailable:
        return Extraction(doc_type=DocType.UNKNOWN, fields={}, raw_notes="llm_unavailable")
    ocr = await asyncio.to_thread(ocr_text, doc.content, doc.mime)  # once per document
    has_ocr = bool(ocr.strip())
    notes = ext.raw_notes
    if ext.doc_type == DocType.UNKNOWN and has_ocr:
        ext = ext.model_copy(update={"doc_type": _classify(ocr)})
    allowed = FIELDS_BY_TYPE.get(ext.doc_type, [])
    fields: dict[str, ExtractedField] = {}
    for name, f in ext.fields.items():
        if name not in allowed:
            continue
        conf = min(1.0, max(0.0, f.confidence))
        if has_ocr and f.value:
            probe = norm_id(f.value) if name in _ID_FIELDS else f.value
            if not value_in_text(probe, ocr):
                conf = min(conf, 0.5)
        fields[name] = ExtractedField(value=f.value, confidence=conf)
    if not has_ocr:  # cannot confirm != contradicts: leave confidences alone
        notes = f"{notes}; ocr_unavailable" if notes else "ocr_unavailable"
    return ext.model_copy(update={"fields": fields, "raw_notes": notes})


def best_doc(extractions: dict[str, Extraction], doc_type: DocType) -> tuple[str, Extraction] | None:
    """Latest document of this type. The mapping's insertion order is the caller's
    (attempt, id) order, so the last match wins."""
    found = [(i, e) for i, e in extractions.items() if e.doc_type == doc_type]
    return found[-1] if found else None


def extraction_checks(extractions: dict[str, Extraction]) -> list[CheckResult]:
    results = []
    for dt in sorted({e.doc_type for e in extractions.values()}, key=lambda t: t.value):
        doc_id, ext = best_doc(extractions, dt)
        cid, deps = f"extract.{dt.value}", [f"doc:{dt.value}"]
        rule = (
            "Fields read from the document must be confirmed by OCR and have confidence "
            f">= {CONFIDENCE_THRESHOLD}; otherwise they go to staff review."
        )
        if ext.raw_notes and "llm_unavailable" in ext.raw_notes:
            results.append(make_result(
                cid, Stage.extraction, IssueCode.LOW_CONFIDENCE,
                "Document could not be read automatically", rule,
                [Evidence(document_id=doc_id, document_type=dt)], deps))
            continue
        low = [(n, f) for n, f in ext.fields.items()
               if f.value and f.confidence < CONFIDENCE_THRESHOLD]
        if low:
            results.append(make_result(
                cid, Stage.extraction, IssueCode.LOW_CONFIDENCE,
                "Low confidence on: " + ", ".join(n for n, _ in low), rule,
                [Evidence(document_id=doc_id, document_type=dt, field=n,
                          extracted_value=f.value, confidence=f.confidence) for n, f in low],
                deps))
        else:
            results.append(make_result(
                cid, Stage.extraction, None, "All fields read with confidence", rule,
                [Evidence(document_id=doc_id, document_type=dt)], deps))
    return results


def _required(country: str | None) -> list[DocType]:
    return _INDIA if (country or "").strip().upper() in ("IN", "INDIA") else _EU


def intake_checks(submission: dict, extractions: dict[str, Extraction]) -> list[CheckResult]:
    results = []
    for dt in _required(submission.get("country")):
        cid, deps = f"intake.required.{dt.value}", [f"doc:{dt.value}"]
        rule = f"A {dt.value} document is required for this vendor's country."
        if best_doc(extractions, dt) is not None:
            results.append(make_result(
                cid, Stage.intake, None, f"{dt.value} provided", rule,
                [Evidence(document_type=dt)], deps))
        else:
            results.append(make_result(
                cid, Stage.intake, IssueCode.DOC_MISSING, f"{dt.value} not provided", rule,
                [Evidence(document_type=dt)], deps,
                vendor_text=f"Please upload a {_REQUEST_TEXT[dt]}."))
    for doc_id, ext in extractions.items():
        if ext.doc_type == DocType.UNKNOWN:
            results.append(make_result(
                f"intake.unreadable.{doc_id}", Stage.intake, IssueCode.DOC_UNREADABLE,
                "Document type could not be identified",
                "Every uploaded document must be identifiable.",
                [Evidence(document_id=doc_id, document_type=DocType.UNKNOWN)], ["doc:UNKNOWN"],
                vendor_text="We could not read one of your uploaded files. Please upload a "
                            "clear, complete scan or photo of the document."))
    return results
