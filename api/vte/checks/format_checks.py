"""Format validation stage: checks the vendor's FORM fields (not documents)."""
import re
from collections.abc import Callable

from vte.checks.catalog import make_result
from vte.checks.formats import (
    is_valid_eu_vat,
    is_valid_gstin,
    is_valid_iban,
    is_valid_ifsc,
    is_valid_indian_phone,
    is_valid_pan,
    is_valid_pincode,
    norm_id,
    pan_from_gstin,
)
from vte.models import CheckResult, Evidence, IssueCode, Stage

_EU = ("DE", "FR", "NL")


_COUNTRY_ALIASES = {
    "IN": "IN", "INDIA": "IN", "DE": "DE", "GERMANY": "DE",
    "FR": "FR", "FRANCE": "FR", "NL": "NL", "NETHERLANDS": "NL",
}
_COUNTRY_NAMES = {"DE": "German", "FR": "French", "NL": "Dutch"}


def _present(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _evidence(field: str, value: object) -> list[Evidence]:
    return [Evidence(field=field, extracted_value=value if isinstance(value, str) else None)]


def _field_check(
    sub: dict, field: str, label: str, check_id: str, rule: str, valid: Callable[[str], bool]
) -> CheckResult:
    value = sub.get(field)
    dep = [f"field:{field}"]
    if not _present(value):
        return make_result(
            check_id, Stage.format, IssueCode.FIELD_INVALID,
            f"{label} is missing", rule, _evidence(field, value), dep,
            vendor_text=f"Please enter the {label}.",
        )
    if valid(value):
        return make_result(
            check_id, Stage.format, None, f"{label} format is valid", rule,
            _evidence(field, value), dep,
        )
    return make_result(
        check_id, Stage.format, IssueCode.FIELD_INVALID,
        f"{label} is not in a valid format", rule, _evidence(field, value), dep,
        vendor_text=f"The {label} you entered isn't in a valid format. Please re-enter it.",
    )


def _is_indian_number(s: str) -> bool:
    t = re.sub(r"[\s\-]", "", s)
    return not t.startswith("+") or t.startswith("+91")


def _phone_check(sub: dict, country: str) -> CheckResult:
    value = sub.get("phone")
    rule = (
        "Indian phone numbers must be 10 digits starting 6-9, optionally prefixed +91, 91 or 0; "
        "non-Indian numbers are not format-checked"
    )
    if _present(value) and (country in _EU or not _is_indian_number(value)):
        return make_result(
            "format.phone", Stage.format, None, "non-Indian number, format not checked",
            rule, _evidence("phone", value), ["field:phone"],
        )
    return _field_check(sub, "phone", "phone number", "format.phone", rule, is_valid_indian_phone)


def _iban_check(sub: dict, country: str) -> CheckResult:
    rule = (
        f"{country} IBAN must start with {country}, have the correct length "
        "and a valid mod-97 check"
    )

    def valid(v: str) -> bool:
        return is_valid_iban(v) and norm_id(v).startswith(country)

    res = _field_check(sub, "iban", "IBAN", "format.iban", rule, valid)
    value = sub.get("iban")
    if res.issue_code is not None and _present(value) and is_valid_iban(value):
        # valid IBAN, but for a different country than claimed
        return make_result(
            "format.iban", Stage.format, IssueCode.FIELD_INVALID,
            f"IBAN is not a {country} IBAN", rule, _evidence("iban", value), ["field:iban"],
            vendor_text=(
                f"The IBAN you entered isn't a valid {_COUNTRY_NAMES[country]} IBAN. "
                "Please re-enter it."
            ),
        )
    return res


def format_checks(submission: dict) -> list[CheckResult]:
    raw = submission.get("country")
    country = _COUNTRY_ALIASES.get(raw.strip().upper()) if isinstance(raw, str) else None
    out: list[CheckResult] = []
    if country is None:
        return [make_result(
            "format.country", Stage.format, IssueCode.FIELD_INVALID,
            "Country is missing or unsupported",
            "Country must be one of India, Germany, France or the Netherlands",
            _evidence("country", raw), ["field:country"],
            vendor_text="Please select your country (India, Germany, France or the Netherlands).",
        )]
    if country == "IN":
        gst = _field_check(
            submission, "gstin", "GSTIN", "format.gstin",
            "GSTIN must be 15 characters: state code, PAN, entity number, 'Z', check character",
            is_valid_gstin,
        )
        pan = _field_check(
            submission, "pan", "PAN", "format.pan",
            "PAN must be 10 characters: 5 letters, 4 digits, 1 letter",
            is_valid_pan,
        )
        out += [gst, pan]
        if gst.issue_code is None and pan.issue_code is None:
            same = pan_from_gstin(submission["gstin"]) == norm_id(submission["pan"])
            rule = "Characters 3-12 of the GSTIN must equal the PAN"
            dep = ["field:gstin", "field:pan"]
            ev = _evidence("gstin", submission["gstin"]) + _evidence("pan", submission["pan"])
            if same:
                out.append(make_result(
                    "format.pan_in_gstin", Stage.format, None,
                    "PAN matches the PAN inside the GSTIN", rule, ev, dep,
                ))
            else:
                out.append(make_result(
                    "format.pan_in_gstin", Stage.format, IssueCode.FIELD_INVALID,
                    "PAN does not match the PAN inside the GSTIN", rule, ev, dep,
                    vendor_text=(
                        "The PAN you entered doesn't match the PAN inside your GSTIN. "
                        "Please check both."
                    ),
                ))
        out.append(_field_check(
            submission, "ifsc", "IFSC code", "format.ifsc",
            "IFSC must be 11 characters: 4 letters, '0', 6 letters or digits",
            is_valid_ifsc,
        ))
        out.append(_phone_check(submission, country))
        out.append(_field_check(
            submission, "pincode", "PIN code", "format.pincode",
            "PIN code must be 6 digits and not start with 0",
            is_valid_pincode,
        ))
    elif country in _EU:
        out.append(_field_check(
            submission, "vat_number", "VAT number", "format.vat",
            f"{country} VAT number must match the {country} national format",
            lambda v: is_valid_eu_vat(v, country),  # type: ignore[arg-type]
        ))
        out.append(_iban_check(submission, country))
        out.append(_phone_check(submission, country))
    return out
