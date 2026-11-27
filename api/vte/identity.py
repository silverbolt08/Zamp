"""Stable vendor identity across runs: tax id + normalised legal name."""
from vte.checks.formats import norm_id
from vte.checks.names import normalise_company


def vendor_key(submission: dict) -> str:
    tax_id = submission.get("gstin") or submission.get("vat_number") or ""
    name = submission.get("legal_name") or ""
    return f"{norm_id(tax_id if isinstance(tax_id, str) else '')}|" \
           f"{normalise_company(name if isinstance(name, str) else '')}"
