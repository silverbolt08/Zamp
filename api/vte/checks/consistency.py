"""Consistency stage: the vendor's form against the documents and the mock GST registry.

Registry values go only into `Evidence.reference_value` (staff only), never into vendor_text.
Vendor text names the document and the field, never either value.
"""
from __future__ import annotations

from datetime import date, datetime

from vte.checks import registry_lookup
from vte.checks.catalog import make_result
from vte.checks.formats import is_valid_gstin, norm_id
from vte.checks.intake import CONFIDENCE_THRESHOLD, best_doc
from vte.checks.names import PASS_AT, REVIEW_AT, looks_like_person, name_score
from vte.llm.schemas import Extraction
from vte.models import CheckResult, DocType, Evidence, IssueCode, Stage

STALE_AFTER_DAYS = 90
FUTURE_GRACE_DAYS = 1  # a date more than this many days after today goes to staff
_NO_REGISTRY_NAME_SEVERITY = 0.4

_DOC_LABEL = {
    DocType.GST_CERTIFICATE: "GST certificate",
    DocType.PAN_CARD: "PAN card",
    DocType.BANK_PROOF: "bank document",
    DocType.ADDRESS_PROOF: "address proof",
    DocType.VAT_CERTIFICATE: "VAT certificate",
}
_FIELD_LABEL = {
    "gstin": "GSTIN", "legal_name": "legal name", "pan": "PAN",
    "account_number": "account number", "ifsc": "IFSC code", "iban": "IBAN",
    "vat_number": "VAT number", "address": "address",
}
# (doc type, document field, form field, comparison)
_INDIA_PAIRS = [
    (DocType.GST_CERTIFICATE, "gstin", "gstin", "id"),
    (DocType.GST_CERTIFICATE, "legal_name", "legal_name", "name"),
    (DocType.PAN_CARD, "pan", "pan", "id"),
    (DocType.BANK_PROOF, "account_number", "bank_account", "id"),
    (DocType.BANK_PROOF, "ifsc", "ifsc", "id"),
]
_EU_PAIRS = [
    (DocType.VAT_CERTIFICATE, "vat_number", "vat_number", "id"),
    (DocType.VAT_CERTIFICATE, "legal_name", "legal_name", "name"),
    (DocType.BANK_PROOF, "iban", "iban", "id"),
]
_DATE_FORMATS = ("%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%Y-%m-%d",
                 "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%B-%Y")
_HOLDER_PERSON_TEXT = (
    "The bank account is in an individual's name. Please provide an account held in the "
    "company's registered name, with a cancelled cheque or bank letter for it.")
_HOLDER_MISMATCH_TEXT = (
    "The account holder name on your bank document doesn't match your company's legal name. "
    "Please provide an account held in the company's registered name, with a cancelled cheque "
    "or bank letter for it.")
_STALE_TEXT = (
    "Your address proof is more than 90 days old. Please upload an address proof dated "
    "within the last 90 days (for example a recent utility bill).")


def parse_doc_date(text: str | None) -> date | None:
    """dd/mm/yyyy, dd.mm.yyyy, dd-mm-yyyy, yyyy-mm-dd or '12 Nov 2026'; None if unreadable."""
    if not isinstance(text, str):
        return None
    s = " ".join(text.replace(",", " ").split())
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _str(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _mismatch_text(doc_type: DocType, field: str) -> str:
    doc, label = _DOC_LABEL[doc_type], _FIELD_LABEL[field]
    return (f"The {label} on your {doc} doesn't match the {label} you entered. "
            f"Please check and re-enter it, or upload the correct {doc}.")


_Latest = dict[DocType, tuple[str, Extraction] | None]  # newest document per type


def _doc_ev(doc_id: str, ext: Extraction, field: str) -> Evidence:
    f = ext.fields.get(field)
    return Evidence(document_id=doc_id, document_type=ext.doc_type, field=field,
                    extracted_value=f.value if f else None,
                    confidence=f.confidence if f else None)


def _readable(ext: Extraction, field: str) -> str | None:
    """The document's value for `field` if present and confidently read, else None."""
    f = ext.fields.get(field)
    if f is None or f.confidence < CONFIDENCE_THRESHOLD:
        return None
    return _str(f.value)


def _skip_reason(ext: Extraction, field: str, label: str, doc_label: str) -> str | None:
    """Why the document's `field` can't be compared, or None if it can."""
    f = ext.fields.get(field)
    if f is None or _str(f.value) is None:
        return f"Skipped: {label} empty on the {doc_label}"
    if f.confidence < CONFIDENCE_THRESHOLD:
        return f"Skipped: {label} not confidently read from the {doc_label}"
    return None


def _pair_check(sub: dict, docs: _Latest, doc_type: DocType, field: str, form_field: str,
                kind: str) -> CheckResult:
    cid = f"consistency.match.{field}"
    deps = [f"field:{form_field}", f"doc:{doc_type.value}"]
    label, doc_label = _FIELD_LABEL[field], _DOC_LABEL[doc_type]
    rule = (f"The {label} entered must match the {label} on the {doc_label}"
            + (f" (name similarity >= {PASS_AT}; {REVIEW_AT}-{PASS_AT - 1} goes to staff review)."
               if kind == "name" else " (compared ignoring spaces, dashes, dots and case)."))
    form_value = _str(sub.get(form_field))
    form_ev = Evidence(field=form_field, extracted_value=form_value)
    found = docs.get(doc_type)
    if found is None:
        return make_result(cid, Stage.consistency, None, f"Skipped: no {doc_label}", rule,
                           [form_ev], deps)
    doc_id, ext = found
    ev = [form_ev, _doc_ev(doc_id, ext, field)]
    skip = _skip_reason(ext, field, label, doc_label)
    if skip:
        return make_result(cid, Stage.consistency, None, skip, rule, ev, deps)
    doc_value = _readable(ext, field)
    if form_value is None:
        return make_result(cid, Stage.consistency, None, f"Skipped: {label} not entered",
                           rule, ev, deps)
    if kind == "id":
        if norm_id(form_value) == norm_id(doc_value):
            return make_result(cid, Stage.consistency, None,
                               f"{label} matches the {doc_label}", rule, ev, deps)
        return make_result(cid, Stage.consistency, IssueCode.FIELD_MISMATCH,
                           f"{label} differs from the {doc_label}", rule, ev, deps,
                           vendor_text=_mismatch_text(doc_type, field))
    score = name_score(form_value, doc_value)
    if score >= PASS_AT:
        return make_result(cid, Stage.consistency, None,
                           f"{label} matches the {doc_label} (score {score})", rule, ev, deps)
    if score >= REVIEW_AT:
        return make_result(cid, Stage.consistency, IssueCode.NAME_PARTIAL_MATCH,
                           f"{label} partly matches the {doc_label} (score {score})",
                           rule, ev, deps)
    return make_result(cid, Stage.consistency, IssueCode.FIELD_MISMATCH,
                       f"{label} differs from the {doc_label} (score {score})", rule, ev, deps,
                       vendor_text=_mismatch_text(doc_type, field))


def _address_check(sub: dict, docs: _Latest) -> CheckResult:
    cid, doc_type = "consistency.match.address", DocType.ADDRESS_PROOF
    deps = ["field:address", "field:pincode", f"doc:{doc_type.value}"]
    rule = (f"The address proof's PIN/postal code must equal the one entered and its address "
            f"must score >= {REVIEW_AT} against the address entered.")
    form_addr, form_pin = _str(sub.get("address")), _str(sub.get("pincode"))
    form_ev = [Evidence(field="address", extracted_value=form_addr),
               Evidence(field="pincode", extracted_value=form_pin)]
    found = docs.get(doc_type)
    if found is None:
        return make_result(cid, Stage.consistency, None, "Skipped: no address proof", rule,
                           form_ev, deps)
    doc_id, ext = found
    ev = form_ev + [_doc_ev(doc_id, ext, "address"), _doc_ev(doc_id, ext, "pincode")]
    skip = (_skip_reason(ext, "address", "address", "address proof")
            or _skip_reason(ext, "pincode", "PIN/postal code", "address proof"))
    if skip:
        return make_result(cid, Stage.consistency, None, skip, rule, ev, deps)
    doc_addr, doc_pin = _readable(ext, "address"), _readable(ext, "pincode")
    if form_addr is None or form_pin is None:
        return make_result(cid, Stage.consistency, None, "Skipped: address not entered",
                           rule, ev, deps)
    score = name_score(form_addr, doc_addr)
    if norm_id(form_pin) == norm_id(doc_pin) and score >= REVIEW_AT:
        return make_result(cid, Stage.consistency, None,
                           f"Address matches the address proof (score {score})", rule, ev, deps)
    return make_result(cid, Stage.consistency, IssueCode.FIELD_MISMATCH,
                       f"Address differs from the address proof (score {score})", rule, ev, deps,
                       vendor_text=_mismatch_text(doc_type, "address"))


def _account_holder_check(sub: dict, docs: _Latest) -> CheckResult:
    cid = "consistency.account_holder"
    deps = ["field:account_holder_name", "field:legal_name", "field:signatory_name",
            f"doc:{DocType.BANK_PROOF.value}"]
    rule = (f"The bank account must be held in the company's name: not an individual's, and "
            f"scoring >= {PASS_AT} against the legal name ({REVIEW_AT}-{PASS_AT - 1} goes to "
            "staff review).")
    legal = _str(sub.get("legal_name"))
    holder, ev = None, []
    found = docs.get(DocType.BANK_PROOF)
    if found is not None:
        doc_id, ext = found
        holder = _readable(ext, "account_holder_name")
        if holder is not None:
            ev.append(_doc_ev(doc_id, ext, "account_holder_name"))
    if holder is None:  # no bank proof, or its holder name was not read: use the form
        holder = _str(sub.get("account_holder_name"))
        ev.append(Evidence(field="account_holder_name", extracted_value=holder))
    ev.append(Evidence(field="legal_name", extracted_value=legal))
    if holder is None or legal is None:
        return make_result(cid, Stage.consistency, None,
                           "Skipped: account holder or legal name not available", rule, ev, deps)
    if looks_like_person(holder, legal, _str(sub.get("signatory_name"))):
        return make_result(cid, Stage.consistency, IssueCode.BANK_ACCOUNT_NOT_IN_COMPANY_NAME,
                           "Account holder looks like an individual", rule, ev, deps,
                           vendor_text=_HOLDER_PERSON_TEXT)
    score = name_score(holder, legal)
    if score >= PASS_AT:
        return make_result(cid, Stage.consistency, None,
                           f"Account holder matches the legal name (score {score})",
                           rule, ev, deps)
    if score >= REVIEW_AT:
        return make_result(cid, Stage.consistency, IssueCode.NAME_PARTIAL_MATCH,
                           f"Account holder partly matches the legal name (score {score})",
                           rule, ev, deps)
    return make_result(cid, Stage.consistency, IssueCode.NAME_MISMATCH,
                       f"Account holder differs from the legal name (score {score})",
                       rule, ev, deps, vendor_text=_HOLDER_MISMATCH_TEXT)


def _registry_checks(sub: dict) -> list[CheckResult]:
    s_cid, n_cid = "consistency.registry_status", "consistency.registry_name"
    s_deps, n_deps = ["field:gstin"], ["field:gstin", "field:legal_name"]
    s_rule = ("The GSTIN must be Active in the GST registry; Cancelled or Suspended rejects, "
              "not found goes to staff review.")
    n_rule = (f"The registry legal name must score >= {PASS_AT} against the legal name entered; "
              "lower goes to staff review.")
    gstin, legal = _str(sub.get("gstin")), _str(sub.get("legal_name"))
    g_ev = Evidence(field="gstin", extracted_value=gstin)
    if gstin is None or not is_valid_gstin(gstin):
        skip = "Skipped: GSTIN is not valid"
        return [make_result(s_cid, Stage.consistency, None, skip, s_rule, [g_ev], s_deps),
                make_result(n_cid, Stage.consistency, None, skip, n_rule, [g_ev], n_deps)]
    row = registry_lookup.find_by_gstin(gstin)
    if row is None:
        return [
            make_result(s_cid, Stage.consistency, IssueCode.GSTIN_NOT_IN_REGISTRY,
                        "GSTIN not found in the registry", s_rule, [g_ev], s_deps),
            make_result(n_cid, Stage.consistency, None, "Skipped: GSTIN not in the registry",
                        n_rule, [g_ev], n_deps),
        ]
    s_ev = [Evidence(field="gstin", extracted_value=gstin, reference_value=row.status)]
    code = {"Cancelled": IssueCode.GSTIN_CANCELLED,
            "Suspended": IssueCode.GSTIN_SUSPENDED}.get(row.status)
    summary = "GSTIN is Active in the registry" if code is None else (
        f"GSTIN is {row.status.lower()} in the registry")
    out = [make_result(s_cid, Stage.consistency, code, summary, s_rule, s_ev, s_deps)]
    n_ev = [Evidence(field="legal_name", extracted_value=legal, reference_value=row.legal_name)]
    if legal is None:
        out.append(make_result(n_cid, Stage.consistency, None, "Skipped: legal name not entered",
                               n_rule, n_ev, n_deps))
        return out
    score = name_score(row.legal_name, legal)
    if score >= PASS_AT:
        out.append(make_result(n_cid, Stage.consistency, None,
                               f"Registry legal name matches (score {score})",
                               n_rule, n_ev, n_deps))
    else:
        out.append(make_result(
            n_cid, Stage.consistency, IssueCode.REGISTRY_NAME_PARTIAL,
            f"Registry legal name {'partly matches' if score >= REVIEW_AT else 'differs'} "
            f"(score {score})", n_rule, n_ev, n_deps,
            severity=None if score >= REVIEW_AT else _NO_REGISTRY_NAME_SEVERITY))
    return out


def _age_check(docs: _Latest, today: date) -> CheckResult:
    cid, deps = "consistency.address_proof_age", [f"doc:{DocType.ADDRESS_PROOF.value}"]
    rule = (f"The address proof must be dated within the last {STALE_AFTER_DAYS} days; a date "
            f"more than {FUTURE_GRACE_DAYS} day after today goes to staff review.")
    found = docs.get(DocType.ADDRESS_PROOF)
    if found is None:
        return make_result(cid, Stage.consistency, None, "Skipped: no address proof", rule,
                           [Evidence(document_type=DocType.ADDRESS_PROOF)], deps)
    doc_id, ext = found
    ev = [_doc_ev(doc_id, ext, "document_date")]
    # Only the OCR-confirmed, confidently read printed date decides; issued_on is LLM-only.
    issued = parse_doc_date(_readable(ext, "document_date"))
    if issued is None:
        return make_result(cid, Stage.consistency, None, "Skipped: document date unreadable",
                           rule, ev, deps)
    age = (today - issued).days
    if age < -FUTURE_GRACE_DAYS:
        return make_result(cid, Stage.consistency, IssueCode.LOW_CONFIDENCE,
                           "Document date is in the future — staff to verify",
                           rule, ev, deps)
    if age > STALE_AFTER_DAYS:
        return make_result(cid, Stage.consistency, IssueCode.DOC_STALE,
                           f"Address proof is {age} days old", rule, ev, deps,
                           vendor_text=_STALE_TEXT)
    return make_result(cid, Stage.consistency, None, f"Address proof is {age} days old",
                       rule, ev, deps)


def _is_india(sub: dict) -> bool:
    c = sub.get("country")
    return isinstance(c, str) and c.strip().upper() in ("IN", "INDIA")


def consistency_checks(submission: dict, extractions: dict[str, Extraction], today: date,
                       attempts: dict[str, int]) -> list[CheckResult]:
    docs: _Latest = {dt: best_doc(extractions, dt, attempts) for dt in DocType}
    india = _is_india(submission)
    out = [_pair_check(submission, docs, *p) for p in (_INDIA_PAIRS if india else _EU_PAIRS)]
    out.append(_address_check(submission, docs))
    out.append(_account_holder_check(submission, docs))
    if india:
        out += _registry_checks(submission)
    out.append(_age_check(docs, today))
    return out
