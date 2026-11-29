"""Document integrity signals.

- `integrity.metadata.<doc_id>`: the file says it was produced or saved by editing software, or a
  PDF was modified more than a day after it was created. A signal, never proof: staff review.
- `integrity.registry_gstin` (India): the registry knows this company (same name at the same
  PIN code) under a different GSTIN than the one printed on its certificate: hard fail.
"""
import io
import logging
from datetime import datetime, timedelta

from PIL import Image
from pypdf import PdfReader

from vte.checks import registry_lookup
from vte.checks.catalog import make_result
from vte.checks.formats import norm_id
from vte.checks.intake import CONFIDENCE_THRESHOLD, best_doc
from vte.llm.schemas import Extraction
from vte.models import CheckResult, DocType, DocumentRow, Evidence, IssueCode, Stage

log = logging.getLogger(__name__)

EDITING_SOFTWARE = ["photoshop", "gimp", "illustrator", "canva", "ilovepdf",
                    "pdf-xchange editor", "foxit phantompdf", "sejda"]
MODIFIED_AFTER = timedelta(days=1)
_EXIF_SOFTWARE = 305

_META_RULE = ("A document whose metadata names editing software (e.g. Photoshop, Canva, iLovePDF), "
              "or a PDF modified more than a day after it was created, goes to staff review. "
              "It is a signal, not proof of tampering.")
_GSTIN_RULE = ("The GSTIN printed on the GST certificate must be the registry's GSTIN for the "
               "company registered under this name at this PIN code; a different GSTIN rejects.")


def _editor(text: str | None) -> str | None:
    t = (text or "").lower()
    return next((s for s in EDITING_SOFTWARE if s in t), None)


def _naive(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d.replace(tzinfo=None) - (d.utcoffset() or timedelta(0)) if d.tzinfo else d


def metadata_signals(content: bytes, mime: str) -> list[str]:
    """Plain-language reasons the file looks edited; empty if none (or unreadable)."""
    reasons: list[str] = []
    try:
        if mime == "application/pdf":
            meta = PdfReader(io.BytesIO(content)).metadata
            if meta is None:
                return []
            tools = {str(meta.get(k)) for k in ("/Producer", "/Creator") if meta.get(k)}
            for tool in sorted(t for t in tools if _editor(t)):
                reasons.append(f"PDF saved with “{tool}”")
            created, modified = _naive(meta.creation_date), _naive(meta.modification_date)
            if created and modified and modified - created > MODIFIED_AFTER:
                reasons.append(f"modified {(modified - created).days} days after it was created")
        elif mime in ("image/png", "image/jpeg"):
            with Image.open(io.BytesIO(content)) as img:
                sw = img.info.get("Software") or img.getexif().get(_EXIF_SOFTWARE)
            if _editor(str(sw) if sw else None):
                reasons.append(f"image saved with “{sw}”")
    except Exception:  # an unreadable file is the extraction stage's problem, not a signal
        log.debug("could not read metadata", exc_info=True)
        return []
    return reasons


def _metadata_check(doc: DocumentRow, doc_type: str) -> CheckResult:
    cid = f"integrity.metadata.{doc.id}"
    deps = [f"doc:{doc_type}"]
    reasons = metadata_signals(doc.content, doc.mime)
    ev = [Evidence(document_id=str(doc.id), document_type=doc_type,
                   field="file_metadata", extracted_value="; ".join(reasons) or None)]
    if reasons:
        return make_result(cid, Stage.integrity, IssueCode.EDIT_METADATA,
                           f"{doc.filename} shows signs of editing: {'; '.join(reasons)}",
                           _META_RULE, ev, deps)
    return make_result(cid, Stage.integrity, None, f"{doc.filename}: no editing signs in metadata",
                       _META_RULE, ev, deps)


def _registry_gstin_check(sub: dict, docs: dict) -> CheckResult:
    cid = "integrity.registry_gstin"
    deps = [f"doc:{DocType.GST_CERTIFICATE.value}", "field:legal_name", "field:trade_name",
            "field:pincode"]
    found = docs.get(DocType.GST_CERTIFICATE)
    if found is None:
        return make_result(cid, Stage.integrity, None, "Skipped: no GST certificate",
                           _GSTIN_RULE, [], deps)
    doc_id, ext = found
    f = ext.fields.get("gstin")
    printed = (f.value or "").strip() if f else ""
    ev_printed = Evidence(document_id=doc_id, document_type=DocType.GST_CERTIFICATE,
                          field="gstin", extracted_value=printed or None,
                          confidence=f.confidence if f else None)
    if not printed or f.confidence < CONFIDENCE_THRESHOLD:
        # Not confidently read: the extraction stage already sends that to staff review.
        return make_result(cid, Stage.integrity, None,
                           "Skipped: GSTIN on the certificate not confidently read",
                           _GSTIN_RULE, [ev_printed], deps)
    row = None
    for name in (sub.get("trade_name"), sub.get("legal_name"), sub.get("company_name")):
        if isinstance(name, str) and name.strip():
            row = registry_lookup.find_by_name_and_pincode(name, sub.get("pincode"))
            if row:
                break
    if row is None:
        return make_result(cid, Stage.integrity, None,
                           "No registry entry for this name at this PIN code to compare",
                           _GSTIN_RULE, [ev_printed], deps)
    ev = [ev_printed.model_copy(update={"reference_value": row.gstin})]
    if norm_id(row.gstin) != norm_id(printed):
        return make_result(cid, Stage.integrity, IssueCode.REGISTRY_GSTIN_MISMATCH,
                           "GSTIN on the certificate differs from the registry's GSTIN for "
                           "this company", _GSTIN_RULE, ev, deps)
    return make_result(cid, Stage.integrity, None,
                       "GSTIN on the certificate matches the registry", _GSTIN_RULE, ev, deps)


def _is_india(sub: dict) -> bool:
    c = sub.get("country")
    return isinstance(c, str) and c.strip().upper() in ("IN", "INDIA")


def integrity_checks(submission: dict, documents: list[DocumentRow],
                     extractions: dict[str, Extraction], attempts: dict[str, int]
                     ) -> list[CheckResult]:
    """Every document the run ever received is checked (a replaced document keeps its signal:
    staff should still see that an edited file was sent)."""
    out = []
    for doc in documents:
        ext = extractions.get(str(doc.id))
        doc_type = (ext.doc_type.value if ext else None) or doc.doc_type or DocType.UNKNOWN.value
        out.append(_metadata_check(doc, doc_type))
    if _is_india(submission):
        docs = {dt: best_doc(extractions, dt, attempts) for dt in DocType}
        out.append(_registry_gstin_check(submission, docs))
    return out
