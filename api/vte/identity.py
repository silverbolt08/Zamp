"""Stable vendor identity across runs: tax id + normalised legal name."""
from vte.checks.formats import norm_id
from vte.checks.names import normalise_company


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def vendor_key(submission: dict) -> str | None:
    """`<tax id>|<normalised legal name>`; None when both parts are empty."""
    tax_id = norm_id(_text(submission.get("gstin") or submission.get("vat_number")))
    name = normalise_company(_text(submission.get("legal_name")))
    if not tax_id and not name:
        return None
    return f"{tax_id}|{name}"
