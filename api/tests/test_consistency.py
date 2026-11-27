"""Consistency stage: form vs documents, form vs the mock GST registry, address-proof age."""
import hashlib
import json
from datetime import date
from pathlib import Path

import pytest

from synth.registry import RegistryRow, load_registry
from vte.checks import registry_lookup
from vte.checks.consistency import consistency_checks, parse_doc_date
from vte.checks.formats import gstin_check_char, norm_id
from vte.llm.schemas import ExtractedField, Extraction
from vte.models import DocType, IssueCode, Outcome, Stage

API = Path(__file__).resolve().parent.parent
SYNTH = API / "synth_out"
TODAY = date(2026, 11, 27)  # synth BUILD_DATE
CONSISTENCY_CODES = {
    "FIELD_MISMATCH", "BANK_ACCOUNT_NOT_IN_COMPANY_NAME", "NAME_MISMATCH", "NAME_PARTIAL_MATCH",
    "GSTIN_CANCELLED", "GSTIN_SUSPENDED", "GSTIN_NOT_IN_REGISTRY", "REGISTRY_NAME_PARTIAL",
    "DOC_STALE",
}
DEMO = ["HP", "E1", "E2A", "E2B", "E3", "E4"]
EVAL = sorted(p.name for p in (SYNTH / "eval").iterdir())


@pytest.fixture(scope="module")
def truth() -> dict:
    return json.loads((SYNTH / "truth_index.json").read_text("utf-8"))


@pytest.fixture(autouse=True)
def _real_registry():
    registry_lookup.use_registry(None)
    yield
    registry_lookup.use_registry(None)


def load(folder: Path, truth: dict) -> tuple[dict, dict[str, Extraction], dict[str, int]]:
    sub = json.loads((folder / "submission.json").read_text("utf-8"))
    exts = {}
    for name in sub["documents"]:
        sha = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        exts[name] = Extraction.model_validate(truth[sha])
    return sub, exts, {k: 1 for k in exts}


def run(sid: str, truth: dict, sub_edit: dict | None = None) -> list:
    sub, exts, att = load(SYNTH / "eval" / sid, truth)
    return consistency_checks({**sub, **(sub_edit or {})}, exts, TODAY, att)


def by_id(results) -> dict:
    return {r.check_id: r for r in results}


def codes(results) -> set[str]:
    return {r.issue_code.value for r in results if r.issue_code is not None}


# -- briefed scenarios ------------------------------------------------------------------
@pytest.mark.parametrize("sid", ["HP", "E2A"])
def test_clean_vendors_all_ok(sid, truth):
    res = run(sid, truth)
    assert res and all(r.outcome is Outcome.ok for r in res), [
        (r.check_id, r.issue_code) for r in res if r.issue_code]
    assert all(r.stage is Stage.consistency for r in res)
    ids = set(by_id(res))
    assert {"consistency.match.gstin", "consistency.match.legal_name", "consistency.match.pan",
            "consistency.match.account_number", "consistency.match.ifsc",
            "consistency.match.address", "consistency.account_holder",
            "consistency.registry_status", "consistency.registry_name",
            "consistency.address_proof_age"} <= ids


def test_e2b_personal_account(truth):
    r = by_id(run("E2B", truth))["consistency.account_holder"]
    assert r.issue_code is IssueCode.BANK_ACCOUNT_NOT_IN_COMPANY_NAME
    assert r.outcome is Outcome.vendor_action
    assert r.vendor_text == (
        "The bank account is in an individual's name. Please provide an account held in the "
        "company's registered name, with a cancelled cheque or bank letter for it.")


@pytest.mark.parametrize("sid,code", [("V07", IssueCode.GSTIN_CANCELLED),
                                      ("V08", IssueCode.GSTIN_SUSPENDED)])
def test_registry_status_hard_fails(sid, code, truth):
    r = by_id(run(sid, truth))["consistency.registry_status"]
    assert r.issue_code is code and r.outcome is Outcome.hard_fail
    assert r.vendor_text is None
    assert any(e.reference_value for e in r.evidence)


def test_v11_stale_address_proof(truth):
    r = by_id(run("V11", truth))["consistency.address_proof_age"]
    assert r.issue_code is IssueCode.DOC_STALE and r.outcome is Outcome.vendor_action
    assert "90 days" in r.vendor_text


def test_v23_pan_mismatch(truth):
    res = by_id(run("V23", truth))
    r = res["consistency.match.pan"]
    assert r.issue_code is IssueCode.FIELD_MISMATCH
    assert r.vendor_text == ("The PAN on your PAN card doesn't match the PAN you entered. "
                             "Please check and re-enter it, or upload the correct PAN card.")
    vals = {e.extracted_value for e in r.evidence}
    assert {"SSQCT3323C", "XUWCT9432D"} <= vals
    assert not any(v in r.vendor_text for v in vals)


def test_v25_registry_name_partial(truth):
    r = by_id(run("V25", truth))["consistency.registry_name"]
    assert r.issue_code is IssueCode.REGISTRY_NAME_PARTIAL and r.outcome is Outcome.staff_review
    assert r.evidence[0].reference_value  # registry legal name, staff only
    assert r.vendor_text is None


@pytest.mark.parametrize("registry_name,severity", [
    ("Sahyadri Spice Traders Private Limited", 0.2),  # 75-89: partial
    ("Konkan Agro Exports Pvt Ltd", 0.4),             # < 75: still staff review, weightier
])
def test_registry_name_bands(registry_name, severity, truth):
    real = registry_lookup.find_by_gstin("27BSICS4822J1Z1")
    registry_lookup.use_registry([real.model_copy(update={"legal_name": registry_name})])
    r = by_id(run("HP", truth))["consistency.registry_name"]
    assert r.issue_code is IssueCode.REGISTRY_NAME_PARTIAL
    assert r.outcome is Outcome.staff_review and r.severity == severity
    assert r.evidence[0].reference_value == registry_name
    assert registry_name not in r.summary


def _fresh_gstin(state: str, pan: str) -> str:
    first = f"{state}{pan}1Z"
    return first + gstin_check_char(first)


def test_unknown_gstin_not_in_registry(truth):
    gstin = _fresh_gstin("27", "AAACZ9999Q")
    assert registry_lookup.find_by_gstin(gstin) is None
    res = by_id(run("HP", truth, {"gstin": gstin, "pan": "AAACZ9999Q"}))
    r = res["consistency.registry_status"]
    assert r.issue_code is IssueCode.GSTIN_NOT_IN_REGISTRY
    assert r.outcome is Outcome.staff_review
    assert res["consistency.registry_name"].outcome is Outcome.ok
    assert res["consistency.registry_name"].summary.startswith("Skipped")


def test_v12_invalid_gstin_skips_registry(truth):
    res = by_id(run("V12", truth))
    for cid in ("consistency.registry_status", "consistency.registry_name"):
        assert res[cid].outcome is Outcome.ok
        assert res[cid].summary == "Skipped: GSTIN is not valid"
    assert res["consistency.match.gstin"].issue_code is IssueCode.FIELD_MISMATCH


# -- every vendor agrees with the ground truth ------------------------------------------
CASES = [("eval", s) for s in EVAL] + [("scenarios", s) for s in DEMO]


@pytest.mark.parametrize("dataset,sid", CASES, ids=[f"{d}/{s}" for d, s in CASES])
def test_codes_match_ground_truth(dataset, sid, truth):
    gt = json.loads((SYNTH / "ground_truth.json").read_text("utf-8"))
    sub, exts, att = load(SYNTH / dataset / sid, truth)
    res = consistency_checks(sub, exts, TODAY, att)
    assert codes(res) == set(gt[sid]["codes"]) & CONSISTENCY_CODES


def test_eval_set_is_complete():
    assert len(EVAL) == 25 and len(CASES) == 31


@pytest.mark.parametrize("sid", EVAL)
def test_no_vendor_text_leaks_values(sid, truth):
    sub, exts, att = load(SYNTH / "eval" / sid, truth)
    res = consistency_checks(sub, exts, TODAY, att)
    secrets: set[str] = set()
    for row in load_registry(API / "vte" / "data" / "gst_registry.csv"):
        secrets |= {row.legal_name, row.trade_name, row.address, row.gstin}
    secrets |= {v for v in sub.values() if isinstance(v, str) and len(v) >= 5}
    secrets |= {f.value for e in exts.values() for f in e.fields.values()
                if f.value and len(f.value) >= 5}
    for r in res:
        if r.vendor_text:
            low = r.vendor_text.lower()
            assert not any(s.lower() in low for s in secrets), (r.check_id, r.vendor_text)


# -- rule details -----------------------------------------------------------------------
def _hp(truth):
    return load(SYNTH / "eval" / "HP", truth)


def _set_field(exts, doc_type, field, value=None, confidence=None):
    for k, e in exts.items():
        if e.doc_type == doc_type:
            f = e.fields[field]
            e.fields[field] = ExtractedField(
                value=f.value if value is None else value,
                confidence=f.confidence if confidence is None else confidence)
            return k
    raise AssertionError(doc_type)


def test_low_confidence_field_is_skipped(truth):
    sub, exts, att = _hp(truth)
    _set_field(exts, DocType.PAN_CARD, "pan", "XUWCT9432D", 0.5)
    r = by_id(consistency_checks(sub, exts, TODAY, att))["consistency.match.pan"]
    assert r.outcome is Outcome.ok and r.summary.startswith("Skipped")


def test_missing_document_is_skipped(truth):
    sub, exts, att = _hp(truth)
    exts = {k: e for k, e in exts.items() if e.doc_type != DocType.PAN_CARD}
    r = by_id(consistency_checks(sub, exts, TODAY, att))["consistency.match.pan"]
    assert r.outcome is Outcome.ok and r.summary.startswith("Skipped")


def test_ids_compared_after_norm_id(truth):
    sub, exts, att = _hp(truth)
    res = by_id(consistency_checks({**sub, "ifsc": "kmbl 0zprfk3", "gstin": "27-bsics4822j1z1"},
                                   exts, TODAY, att))
    assert res["consistency.match.ifsc"].outcome is Outcome.ok
    assert res["consistency.match.gstin"].outcome is Outcome.ok


def test_latest_attempt_document_wins(truth):
    sub, exts, att = _hp(truth)
    old = next(k for k, e in exts.items() if e.doc_type == DocType.PAN_CARD)
    bad = exts[old].model_copy(deep=True)
    bad.fields["pan"] = ExtractedField(value="XUWCT9432D", confidence=0.95)
    exts = {"stale_pan": bad, **exts}
    att = {**att, "stale_pan": 1, old: 2}
    assert by_id(consistency_checks(sub, exts, TODAY, att))[
        "consistency.match.pan"].outcome is Outcome.ok
    att = {**att, "stale_pan": 3}
    assert by_id(consistency_checks(sub, exts, TODAY, att))[
        "consistency.match.pan"].issue_code is IssueCode.FIELD_MISMATCH


@pytest.mark.parametrize("doc_name,code", [
    ("Sahyadri Spice Traders Private Limited", IssueCode.NAME_PARTIAL_MATCH),
    ("Konkan Agro Exports Pvt Ltd", IssueCode.FIELD_MISMATCH),
])
def test_legal_name_fuzzy_bands(doc_name, code, truth):
    sub, exts, att = _hp(truth)
    _set_field(exts, DocType.GST_CERTIFICATE, "legal_name", doc_name)
    r = by_id(consistency_checks(sub, exts, TODAY, att))["consistency.match.legal_name"]
    assert r.issue_code is code
    if r.vendor_text:
        assert "GST certificate" in r.vendor_text and doc_name not in r.vendor_text


def test_address_needs_pincode_and_fuzzy_address(truth):
    sub, exts, att = _hp(truth)
    _set_field(exts, DocType.ADDRESS_PROOF, "pincode", "410502")
    r = by_id(consistency_checks(sub, exts, TODAY, att))["consistency.match.address"]
    assert r.issue_code is IssueCode.FIELD_MISMATCH
    assert "410502" not in r.vendor_text and "410501" not in r.vendor_text
    sub, exts, att = _hp(truth)
    _set_field(exts, DocType.ADDRESS_PROOF, "address", "Gat 112 Chakan MIDC Ph 2 Pune")
    assert by_id(consistency_checks(sub, exts, TODAY, att))[
        "consistency.match.address"].outcome is Outcome.ok
    _set_field(exts, DocType.ADDRESS_PROOF, "address", "77 Marine Drive, Kochi, Kerala")
    assert by_id(consistency_checks(sub, exts, TODAY, att))[
        "consistency.match.address"].issue_code is IssueCode.FIELD_MISMATCH


@pytest.mark.parametrize("holder,code", [
    ("Sahyadri Spices Private Limited", None),
    ("Sahyadri Spice Traders Private Limited", IssueCode.NAME_PARTIAL_MATCH),
    ("Konkan Agro Exports Pvt Ltd", IssueCode.NAME_MISMATCH),
    ("Vikram Deshpande", IssueCode.BANK_ACCOUNT_NOT_IN_COMPANY_NAME),
])
def test_account_holder_bands(holder, code, truth):
    sub, exts, att = _hp(truth)
    _set_field(exts, DocType.BANK_PROOF, "account_holder_name", holder)
    r = by_id(consistency_checks(sub, exts, TODAY, att))["consistency.account_holder"]
    assert r.issue_code is code
    if r.vendor_text:
        assert holder not in r.vendor_text


def test_account_holder_falls_back_to_form(truth):
    sub, exts, att = _hp(truth)
    exts = {k: e for k, e in exts.items() if e.doc_type != DocType.BANK_PROOF}
    sub = {**sub, "account_holder_name": "Vikram Deshpande"}
    r = by_id(consistency_checks(sub, exts, TODAY, att))["consistency.account_holder"]
    assert r.issue_code is IssueCode.BANK_ACCOUNT_NOT_IN_COMPANY_NAME


def test_eu_vendor_has_no_registry_checks(truth):
    res = by_id(run("V15", truth))
    assert not any(c.startswith("consistency.registry") for c in res)
    assert {"consistency.match.vat_number", "consistency.match.iban",
            "consistency.match.legal_name", "consistency.match.address"} <= set(res)
    assert all(r.outcome is Outcome.ok for r in res.values())


def test_eu_iban_mismatch(truth):
    res = by_id(run("V15", truth, {"iban": "DE89370400440532013000"}))
    r = res["consistency.match.iban"]
    assert r.issue_code is IssueCode.FIELD_MISMATCH
    assert "bank" in r.vendor_text.lower() and "IBAN" in r.vendor_text


@pytest.mark.parametrize("text,expected", [
    ("12/11/2026", date(2026, 11, 12)), ("12.11.2026", date(2026, 11, 12)),
    ("12-11-2026", date(2026, 11, 12)), ("2026-11-12", date(2026, 11, 12)),
    ("12 Nov 2026", date(2026, 11, 12)), ("12 November 2026", date(2026, 11, 12)),
    (" 01/02/2026 ", date(2026, 2, 1)), ("31/02/2026", None), ("Nov 2026", None),
    ("", None), (None, None),
])
def test_parse_doc_date(text, expected):
    assert parse_doc_date(text) == expected


def test_age_uses_document_date_when_issued_on_missing(truth):
    sub, exts, att = _hp(truth)
    k = _set_field(exts, DocType.ADDRESS_PROOF, "document_date", "10.07.2026")
    exts[k] = exts[k].model_copy(update={"issued_on": None})
    r = by_id(consistency_checks(sub, exts, TODAY, att))["consistency.address_proof_age"]
    assert r.issue_code is IssueCode.DOC_STALE
    _set_field(exts, DocType.ADDRESS_PROOF, "document_date", "sometime in summer")
    r = by_id(consistency_checks(sub, exts, TODAY, att))["consistency.address_proof_age"]
    assert r.outcome is Outcome.ok and r.summary == "Skipped: document date unreadable"


def _age(truth, document_date, confidence=0.95, issued_on=None):
    sub, exts, att = _hp(truth)
    k = _set_field(exts, DocType.ADDRESS_PROOF, "document_date", document_date, confidence)
    exts[k] = exts[k].model_copy(update={"issued_on": issued_on})
    return by_id(consistency_checks(sub, exts, TODAY, att))["consistency.address_proof_age"]


def test_age_boundary_is_90_days(truth):
    assert _age(truth, "29/08/2026").outcome is Outcome.ok  # exactly 90 days
    assert _age(truth, "28/08/2026").issue_code is IssueCode.DOC_STALE  # 91 days


def test_age_ignores_issued_on(truth):
    # issued_on is LLM-only: it must not decide the age, in either direction
    r = _age(truth, "07/11/2026", 0.4, issued_on=date(2026, 1, 1))
    assert r.outcome is Outcome.ok and r.summary == "Skipped: document date unreadable"
    assert _age(truth, "07/11/2026", issued_on=date(2026, 1, 1)).outcome is Outcome.ok
    assert _age(truth, "10/07/2026", issued_on=date(2026, 11, 20)).issue_code is (
        IssueCode.DOC_STALE)


@pytest.mark.parametrize("document_date,code", [
    ("28/11/2026", None),                     # tomorrow: within the 1-day allowance
    ("29/11/2026", IssueCode.LOW_CONFIDENCE),
    ("01/01/2027", IssueCode.LOW_CONFIDENCE),
])
def test_future_document_date_goes_to_staff(document_date, code, truth):
    r = _age(truth, document_date)
    assert r.issue_code is code
    if code:
        assert r.outcome is Outcome.staff_review and r.vendor_text is None
        assert r.summary == "Document date is in the future — staff to verify"


def test_skip_summaries_distinguish_empty_from_low_confidence(truth):
    sub, exts, att = _hp(truth)
    _set_field(exts, DocType.PAN_CARD, "pan", "", 0.95)
    r = by_id(consistency_checks(sub, exts, TODAY, att))["consistency.match.pan"]
    assert r.outcome is Outcome.ok and r.summary == "Skipped: PAN empty on the PAN card"
    _set_field(exts, DocType.PAN_CARD, "pan", "BSICS4822J", 0.5)
    r = by_id(consistency_checks(sub, exts, TODAY, att))["consistency.match.pan"]
    assert r.summary == "Skipped: PAN not confidently read from the PAN card"


# -- registry lookup --------------------------------------------------------------------
def _row(gstin, legal, trade, pincode, status="Active"):
    return RegistryRow(gstin=gstin, legal_name=legal, trade_name=trade, status=status,
                       address="1 Road", pincode=pincode, state_code=gstin[:2],
                       registered_on=date(2020, 1, 1))


def test_find_by_gstin_normalises():
    assert registry_lookup.find_by_gstin("27 bsics4822j1z1").legal_name == (
        "Sahyadri Spices Private Limited")
    assert registry_lookup.find_by_gstin("") is None


def test_find_by_name_and_pincode():
    a = _row("27AAACA1111A1Z1", "Alpha Foods Pvt Ltd", "Alpha Foods", "400001")
    b = _row("27AAACB2222B1Z1", "Beta Industries LLP", "Betacorp", "400001")
    c = _row("29AAACC3333C1Z1", "Alpha Foods Pvt Ltd", "Alpha Foods", "560001")
    registry_lookup.use_registry([a, b, c])
    assert registry_lookup.find_by_name_and_pincode("ALPHA FOODS PRIVATE LIMITED",
                                                    "400001") == a
    assert registry_lookup.find_by_name_and_pincode("Betacorp", "400001") == b  # trade name
    assert registry_lookup.find_by_name_and_pincode("Alpha Foods", "110001") is None
    assert registry_lookup.find_by_name_and_pincode("Alpha Foods Ltd", " 400 001") == a
    assert registry_lookup.find_by_name_and_pincode("Gamma Motors", "400001") is None
    assert norm_id(registry_lookup.find_by_gstin("27aaaca1111a1z1").gstin) == a.gstin


def test_find_by_name_tie_is_ambiguous():
    a = _row("27AAACA1111A1Z1", "Alpha Foods Pvt Ltd", "Alpha Foods", "400001")
    a2 = _row("27AAACA9999A1Z1", "Alpha Foods Ltd", "Alpha Foods", "400001")
    registry_lookup.use_registry([a, a2])
    assert registry_lookup.find_by_name_and_pincode("Alpha Foods", "400001") is None


def test_override_hook_and_reset():
    registry_lookup.use_registry([])
    assert registry_lookup.find_by_gstin("27BSICS4822J1Z1") is None
    registry_lookup.use_registry(None)
    assert registry_lookup.find_by_gstin("27BSICS4822J1Z1") is not None
