"""Intake and extraction stages: LLM reads, Tesseract confirms, rules decide.

A field the OCR cannot confirm is downgraded to staff review, never rejected.
"""
from __future__ import annotations

import asyncio
import io
import re

from vte.checks.catalog import make_result
from vte.checks.formats import norm_id
from vte.llm.base import LLMProvider, LLMUnavailable
from vte.llm.schemas import (
    FIELDS_BY_TYPE,
    DocumentInput,
    ExtractedField,
    Extraction,
    field_label,
    missing_key_fields,
)
from vte.models import CheckResult, DocType, DocumentRow, Evidence, IssueCode, Stage
from vte.ocr import ocr_text, value_in_text

CONFIDENCE_THRESHOLD = 0.75
_ID_FIELDS = {"gstin", "pan", "ifsc", "account_number", "iban", "vat_number", "pincode"}

# (phrase, weight): strong title phrases weigh 3, weak words 1. A bare GSTIN pattern weighs 0
# because utility bills commonly print one.
_KEYWORDS: dict[DocType, list[tuple[str, int]]] = {
    DocType.GST_CERTIFICATE: [
        ("FORM GST REG-06", 3), ("REGISTRATION CERTIFICATE", 3),
        ("GOODS AND SERVICES TAX", 3), ("GSTIN", 1),
    ],
    DocType.PAN_CARD: [
        ("PERMANENT ACCOUNT NUMBER", 3), ("INCOME TAX DEPARTMENT", 3), ("PAN", 1),
    ],
    DocType.BANK_PROOF: [
        ("CANCELLED CHEQUE", 3), ("IFSC", 3), ("IBAN", 3), ("CANCELLED", 1), ("CHEQUE", 1),
    ],
    DocType.VAT_CERTIFICATE: [
        ("UMSATZSTEUER", 3), ("TVA INTRACOMMUNAUTAIRE", 3), ("NUMÉRO DE TVA", 3),
        ("BTW-NUMMER", 3), ("VAT REGISTRATION", 3), ("VAT", 1), ("TVA", 1), ("BTW", 1),
    ],
    DocType.ADDRESS_PROOF: [
        ("BILL DATE", 3), ("AMOUNT DUE", 3), ("CONSUMER NO", 3), ("ELECTRICITY BILL", 3),
        ("ELECTRICITY", 1), ("UTILITY", 1), ("BILL", 1), ("WATER", 1), ("BROADBAND", 1),
    ],
}
_PATTERNS = {
    dt: [(re.compile(r"(?<!\w)" + re.escape(w) + r"(?!\w)"), wt) for w, wt in ws]
    for dt, ws in _KEYWORDS.items()
}
_INDIA = [DocType.GST_CERTIFICATE, DocType.PAN_CARD, DocType.BANK_PROOF, DocType.ADDRESS_PROOF]
_EU = [DocType.VAT_CERTIFICATE, DocType.BANK_PROOF, DocType.ADDRESS_PROOF]
_REQUEST_TEXT = {
    DocType.GST_CERTIFICATE: "GST registration certificate (Form GST REG-06)",
    DocType.PAN_CARD: "PAN card of the company",
    DocType.BANK_PROOF: "cancelled cheque or bank letter for the company's account",
    DocType.ADDRESS_PROOF: "address proof dated within the last 90 days (e.g. utility bill)",
    DocType.VAT_CERTIFICATE: "VAT registration certificate",
}


def classify_text(ocr: str) -> DocType:
    """Score each type by word-boundary keyword matches; ties and zero -> UNKNOWN."""
    up = ocr.upper()
    scores = {dt: sum(wt for rx, wt in pats if rx.search(up)) for dt, pats in _PATTERNS.items()}
    top = max(scores.values())
    winners = [dt for dt, v in scores.items() if v == top]
    return winners[0] if top > 0 and len(winners) == 1 else DocType.UNKNOWN


UNOPENABLE = "unopenable"


def opens(content: bytes, mime: str) -> bool:
    """False for an empty file, a PDF pdfium cannot open (corrupt, password-protected) or
    with no pages, or an image Pillow cannot decode."""
    if not content:
        return False
    try:
        if mime == "application/pdf":
            import pypdfium2 as pdfium

            pdf = pdfium.PdfDocument(content)
            try:
                return len(pdf) > 0
            finally:
                pdf.close()
        from PIL import Image

        with Image.open(io.BytesIO(content)) as img:
            img.verify()
        return True
    except Exception:  # noqa: BLE001 -- any failure to open means "unreadable file"
        return False


async def extract_document(provider: LLMProvider, doc: DocumentRow) -> Extraction:
    """Read one document. A file that cannot even be opened is not sent to the model: it is
    UNKNOWN with no fields (so intake asks the vendor for a readable copy: DOC_UNREADABLE)."""
    if not await asyncio.to_thread(opens, doc.content, doc.mime):
        return Extraction(doc_type=DocType.UNKNOWN, fields={}, raw_notes=UNOPENABLE)
    try:
        ext = await provider.extract(
            DocumentInput(sha256=doc.sha256, mime=doc.mime, content=doc.content)
        )
    except LLMUnavailable:
        ocr = await asyncio.to_thread(ocr_text, doc.content, doc.mime)
        return Extraction(
            doc_type=classify_text(ocr) if ocr.strip() else DocType.UNKNOWN,
            fields={}, raw_notes="llm_unavailable",
        )
    ocr = await asyncio.to_thread(ocr_text, doc.content, doc.mime)  # once per document
    has_ocr = bool(ocr.strip())
    notes = ext.raw_notes
    if ext.doc_type == DocType.UNKNOWN and has_ocr:
        ext = ext.model_copy(update={"doc_type": classify_text(ocr)})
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


def _is_outage(ext: Extraction) -> bool:
    return bool(ext.raw_notes and "llm_unavailable" in ext.raw_notes)


def best_doc(
    extractions: dict[str, Extraction], doc_type: DocType, attempts: dict[str, int]
) -> tuple[str, Extraction] | None:
    """Latest document of this type: max by (attempt, insertion index)."""
    found = [(attempts.get(i, 0), n, i, e)
             for n, (i, e) in enumerate(extractions.items()) if e.doc_type == doc_type]
    if not found:
        return None
    _, _, doc_id, ext = max(found, key=lambda t: (t[0], t[1]))
    return doc_id, ext


def _has_value(f: ExtractedField) -> bool:
    return bool(f.value and f.value.strip())


def extraction_checks(
    extractions: dict[str, Extraction], attempts: dict[str, int], country: str | None = None
) -> list[CheckResult]:
    """One check per document type (latest document) and per unidentified document. A reading
    with no fields, an empty key field (KEY_FIELDS_BY_TYPE) or a low-confidence field goes to
    staff review; the checks that compare those fields would otherwise skip as ok."""
    rule = (
        "The document's key fields must be read, confirmed by OCR and have confidence "
        f">= {CONFIDENCE_THRESHOLD}; otherwise the document goes to staff review."
    )
    targets: list[tuple[str, str, Extraction]] = []
    for dt in sorted({e.doc_type for e in extractions.values()} - {DocType.UNKNOWN},
                     key=lambda t: t.value):
        doc_id, ext = best_doc(extractions, dt, attempts)
        targets.append((f"extract.{dt.value}", doc_id, ext))
    for doc_id, ext in extractions.items():
        if ext.doc_type == DocType.UNKNOWN:
            targets.append((f"extract.UNKNOWN.{doc_id[:8]}", doc_id, ext))
    results = []
    for cid, doc_id, ext in targets:
        dt = ext.doc_type
        deps = [f"doc:{dt.value}"]
        if _is_outage(ext):
            results.append(make_result(
                cid, Stage.extraction, IssueCode.LOW_CONFIDENCE,
                "Document could not be read automatically", rule,
                [Evidence(document_id=doc_id, document_type=dt)], deps))
            continue
        if dt == DocType.UNKNOWN:
            results.append(make_result(
                cid, Stage.extraction, IssueCode.LOW_CONFIDENCE,
                "Document type could not be identified", rule,
                [Evidence(document_id=doc_id, document_type=dt)], deps))
            continue
        allowed = FIELDS_BY_TYPE.get(dt, [])
        if not any(_has_value(f) for n, f in ext.fields.items() if n in allowed):
            results.append(make_result(
                cid, Stage.extraction, IssueCode.LOW_CONFIDENCE,
                "No fields could be read from the document", rule,
                [Evidence(document_id=doc_id, document_type=dt)], deps))
            continue
        missing = missing_key_fields(dt, ext.fields, country)
        low = [(n, f) for n, f in ext.fields.items()
               if _has_value(f) and f.confidence < CONFIDENCE_THRESHOLD]
        if missing or low:  # one staff-review result per document, naming both problems
            parts = []
            if missing:
                parts.append("Could not read: " + ", ".join(field_label(n) for n in missing))
            if low:
                parts.append("Low confidence on: " + ", ".join(field_label(n) for n, _ in low))
            results.append(make_result(
                cid, Stage.extraction, IssueCode.LOW_CONFIDENCE, "; ".join(parts), rule,
                [Evidence(document_id=doc_id, document_type=dt, field=n) for n in missing]
                + [Evidence(document_id=doc_id, document_type=dt, field=n,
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
    outage_docs = any(e.doc_type == DocType.UNKNOWN and _is_outage(e) for e in extractions.values())
    for dt in _required(submission.get("country")):
        cid, deps = f"intake.required.{dt.value}", [f"doc:{dt.value}"]
        rule = f"A {dt.value} document is required for this vendor's country."
        present = any(e.doc_type == dt for e in extractions.values())
        if present:
            results.append(make_result(
                cid, Stage.intake, None, f"{dt.value} provided", rule,
                [Evidence(document_type=dt)], deps))
        elif outage_docs:  # a document we could not read might be this one
            results.append(make_result(
                cid, Stage.intake, IssueCode.LOW_CONFIDENCE,
                "Could not be read automatically \u2014 staff to verify", rule,
                [Evidence(document_type=dt)], deps))
        else:
            results.append(make_result(
                cid, Stage.intake, IssueCode.DOC_MISSING, f"{dt.value} not provided", rule,
                [Evidence(document_type=dt)], deps,
                vendor_text=f"Please upload your {_REQUEST_TEXT[dt]}."))
    for doc_id, ext in extractions.items():
        if ext.doc_type == DocType.UNKNOWN and not _is_outage(ext):
            results.append(make_result(
                f"intake.unreadable.{doc_id}", Stage.intake, IssueCode.DOC_UNREADABLE,
                "Document type could not be identified",
                "Every uploaded document must be identifiable.",
                [Evidence(document_id=doc_id, document_type=DocType.UNKNOWN)], ["doc:UNKNOWN"],
                vendor_text="We could not read one of your uploaded files. Please upload a "
                            "clear, complete scan or photo of the document."))
    return results
