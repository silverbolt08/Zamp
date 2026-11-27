import json
from pathlib import Path

import pytest

from vte.checks.format_checks import format_checks
from vte.checks.formats import (
    is_valid_eu_vat,
    is_valid_gstin,
    is_valid_iban,
    is_valid_ifsc,
    is_valid_pan,
)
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


@pytest.mark.parametrize("country", ["XX", None, "", " ", 5, "GB"])
def test_unknown_country_flagged(country):
    res = format_checks({"country": country})
    assert len(res) == 1 and res[0].check_id == "format.country"
    assert res[0].issue_code is IssueCode.FIELD_INVALID
    assert res[0].vendor_text == (
        "Please select your country (India, Germany, France or the Netherlands)."
    )
    assert res[0].depends_on == ["field:country"]


def test_country_aliases():
    s = _sub("HP")
    s["country"] = " india "
    assert "format.gstin" in _by_id(format_checks(s))
    s = _sub("V16")
    s["country"] = "nl"
    assert "format.iban" in _by_id(format_checks(s))


def test_unicode_case_folding_rejected():
    assert is_valid_pan("AAPF\u0131" "0939F") is False  # dotless i upper-cases to I
    assert is_valid_iban("NL75VMZB2896725815") is True
    assert is_valid_iban("NL57VMZ\u017fB2896725815") is False  # long s upper-cases to S
    assert is_valid_gstin("27AAPFU0939F1\u017fV") is False
    assert is_valid_ifsc("KMBL0ZPRFK\u017f") is False
    assert is_valid_eu_vat("D\u0131" "545119819", "DE") is False
    assert is_valid_eu_vat("NL089069695B01", "NL") is True


def test_iban_prefix_must_match_country():
    s = _sub("V15")
    s["iban"] = "NL75VMZB2896725815"  # valid NL IBAN on a DE vendor
    r = _by_id(format_checks(s))["format.iban"]
    assert r.issue_code is IssueCode.FIELD_INVALID
    assert r.vendor_text == "The IBAN you entered isn't a valid German IBAN. Please re-enter it."
