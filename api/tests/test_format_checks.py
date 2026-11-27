import json
from pathlib import Path

import pytest

from vte.checks.format_checks import format_checks
from vte.checks.formats import is_valid_gstin, is_valid_iban, is_valid_pan
from vte.models import IssueCode, Outcome

SYNTH = Path(__file__).resolve().parents[1] / "synth_out"


def _sub(sid: str) -> dict:
    for base in ("scenarios", "eval"):
        p = SYNTH / base / sid / "submission.json"
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    raise FileNotFoundError(sid)


def _by_id(results):
    return {r.check_id: r for r in results}


def test_hp_all_pass():
    res = format_checks(_sub("HP"))
    assert {r.check_id for r in res} == {
        "format.gstin", "format.pan", "format.pan_in_gstin",
        "format.ifsc", "format.phone", "format.pincode",
    }
    assert all(r.outcome is Outcome.ok for r in res)


def test_v12_gstin_invalid():
    r = _by_id(format_checks(_sub("V12")))["format.gstin"]
    assert r.issue_code is IssueCode.FIELD_INVALID
    assert r.vendor_text == "The GSTIN you entered isn't in a valid format. Please re-enter it."
    assert r.depends_on == ["field:gstin"]
    assert r.evidence[0].field == "gstin" and r.evidence[0].reference_value is None


def test_v13_pan_in_gstin():
    by = _by_id(format_checks(_sub("V13")))
    r = by["format.pan_in_gstin"]
    assert r.issue_code is IssueCode.FIELD_INVALID
    assert r.vendor_text == (
        "The PAN you entered doesn't match the PAN inside your GSTIN. Please check both."
    )
    assert r.depends_on == ["field:gstin", "field:pan"]
    assert by["format.gstin"].outcome is Outcome.ok


def test_v14_vat_invalid():
    by = _by_id(format_checks(_sub("V14")))
    assert by["format.vat"].issue_code is IssueCode.FIELD_INVALID
    assert by["format.iban"].outcome is Outcome.ok
    assert "format.gstin" not in by


def test_v15_passes_format():
    assert all(r.outcome is Outcome.ok for r in format_checks(_sub("V15")))


def test_v16_iban_invalid():
    by = _by_id(format_checks(_sub("V16")))
    assert by["format.iban"].issue_code is IssueCode.FIELD_INVALID
    assert by["format.vat"].outcome is Outcome.ok
    assert by["format.phone"].outcome is Outcome.ok
    assert "non-Indian" in by["format.phone"].summary


def test_lowercase_and_spaced_input_normalised():
    s = _sub("HP")
    s["gstin"] = " " + s["gstin"].lower()[:2] + " " + s["gstin"].lower()[2:]
    s["pan"] = s["pan"].lower()
    s["ifsc"] = s["ifsc"].lower()
    assert all(r.outcome is Outcome.ok for r in format_checks(s))


def test_missing_field_asks_to_enter():
    s = _sub("HP")
    s["gstin"] = ""
    s["ifsc"] = None
    by = _by_id(format_checks(s))
    assert by["format.gstin"].vendor_text == "Please enter the GSTIN."
    assert by["format.ifsc"].vendor_text == "Please enter the IFSC code."
    assert "format.pan_in_gstin" not in by


def test_missing_phone_and_pincode_labels():
    s = _sub("HP")
    s["phone"] = ""
    s["pincode"] = None
    by = _by_id(format_checks(s))
    assert by["format.phone"].vendor_text == "Please enter the phone number."
    assert by["format.pincode"].vendor_text == "Please enter the PIN code."


def test_nonascii_digits_never_raise():
    assert is_valid_gstin("\u0662\u0667AAPFU0939F1ZV") is False
    assert is_valid_pan("AAPFU\u06f0939F") is False
    assert is_valid_iban("DE\u066005422480845438790788") is False
    s = _sub("HP")
    s["gstin"] = "\u0662\u0667AAPFU0939F1ZV"
    by = _by_id(format_checks(s))
    assert by["format.gstin"].issue_code is IssueCode.FIELD_INVALID


@pytest.mark.parametrize("country", ["XX", None])
def test_unknown_country_yields_no_checks(country):
    assert format_checks({"country": country}) == []
