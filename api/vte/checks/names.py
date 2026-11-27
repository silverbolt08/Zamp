"""Company-name normalisation and fuzzy scoring shared by consistency, integrity and graph."""
import re

from rapidfuzz import fuzz

PASS_AT = 90
REVIEW_AT = 75

_DROP = {"PVT", "PRIVATE", "LTD", "LIMITED", "LLP", "CO", "COMPANY", "INC", "MS", "M/S", "THE"}
# Words that mark a registered company; M/S and THE are prefixes, not company forms.
COMPANY_SUFFIXES = _DROP - {"MS", "M/S", "THE"}
_PUNCT = re.compile(r"[^\w\s]")


def _split(text: str) -> list[str]:
    return _PUNCT.sub(" ", text).split()


def normalise_company(name: str | None) -> str:
    """Upper-case, & -> AND, drop company-form tokens, punctuation -> space, collapse spaces.

    A token is dropped if it is a company-form word once dots/slashes/commas are ignored
    ("M/S.", "Pvt.", "L.L.P.") or if a piece of it is after splitting on punctuation.
    """
    up = (name or "").upper().replace("&", " AND ")
    kept = [t for t in up.split() if t.strip(".,") not in _DROP
            and re.sub(r"[.,/]", "", t) not in _DROP]
    return " ".join(t for t in _split(" ".join(kept)) if t not in _DROP)


def name_score(a: str | None, b: str | None) -> int:
    """token_set_ratio of the normalised names, floored to an int (0-100)."""
    return int(fuzz.token_set_ratio(normalise_company(a), normalise_company(b)))


def has_company_suffix(name: str | None) -> bool:
    return bool(set(_split((name or "").upper())) & COMPANY_SUFFIXES)


def looks_like_person(account_holder: str | None, legal_name: str | None,
                      signatory: str | None) -> bool:
    """True if the account looks held by an individual rather than the company.

    A holder carrying a company suffix, or scoring >= PASS_AT against the legal name, is the
    company. Otherwise it is a person if it matches the signatory, or if it is a 2-4 word
    name without a suffix while the legal name has one.
    """
    if not account_holder:
        return False
    if has_company_suffix(account_holder) or name_score(account_holder, legal_name) >= PASS_AT:
        return False
    if signatory and name_score(account_holder, signatory) >= PASS_AT:
        return True
    return has_company_suffix(legal_name) and 2 <= len(account_holder.split()) <= 4
