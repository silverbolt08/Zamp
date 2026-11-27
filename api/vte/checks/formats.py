"""Pure identifier format validators (GSTIN, PAN, IFSC, phone, pincode, EU VAT, IBAN)."""
import re
from typing import Literal

_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_PHONE_RE = re.compile(r"^(\+91|91|0)?[6-9][0-9]{9}$")
_PIN_RE = re.compile(r"^[1-9][0-9]{5}$")
_VAT_RES = {
    "DE": re.compile(r"^DE[0-9]{9}$"),
    "FR": re.compile(r"^FR[0-9A-Z]{2}[0-9]{9}$"),
    "NL": re.compile(r"^NL[0-9]{9}B[0-9]{2}$"),
}
IBAN_LENGTHS = {"DE": 22, "FR": 27, "NL": 18}


def _ascii(s: str) -> bool:
    return isinstance(s, str) and s.isascii()


def norm_id(s: str) -> str:
    return re.sub(r"[\s\-.]", "", s or "").upper()


def gstin_check_char(first14: str) -> str:
    total = 0
    for i, c in enumerate(first14):
        p = _CHARS.index(c) * (2 if i % 2 else 1)
        total += p // 36 + p % 36
    return _CHARS[(36 - total % 36) % 36]


def is_valid_gstin(s: str) -> bool:
    if not _ascii(s):
        return False
    g = norm_id(s)
    return bool(_GSTIN_RE.match(g)) and gstin_check_char(g[:14]) == g[14]


def pan_from_gstin(gstin: str) -> str:
    return norm_id(gstin)[2:12]


def is_valid_pan(s: str) -> bool:
    if not _ascii(s):
        return False
    return bool(_PAN_RE.match(norm_id(s)))


def is_valid_ifsc(s: str) -> bool:
    if not _ascii(s):
        return False
    return bool(_IFSC_RE.match(norm_id(s)))


def is_valid_indian_phone(s: str) -> bool:
    if not _ascii(s):
        return False
    return bool(_PHONE_RE.match(re.sub(r"[\s\-]", "", s or "")))


def is_valid_pincode(s: str) -> bool:
    if not _ascii(s):
        return False
    return bool(_PIN_RE.match((s or "").strip()))


def is_valid_eu_vat(s: str, country: Literal["DE", "FR", "NL"]) -> bool:
    if not _ascii(s):
        return False
    return bool(_VAT_RES[country].match(norm_id(s)))


def iban_mod97(iban: str) -> int:
    rearranged = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in rearranged)) % 97


def is_valid_iban(s: str) -> bool:
    if not _ascii(s):
        return False
    iban = norm_id(s)
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[0-9A-Z]+", iban):
        return False
    if IBAN_LENGTHS.get(iban[:2]) != len(iban):
        return False
    return iban_mod97(iban) == 1
