"""Mock GST registry lookups. The CSV is read once, on first use."""
from pathlib import Path

from synth.registry import RegistryRow, load_registry
from vte.checks.formats import norm_id
from vte.checks.names import PASS_AT, name_score

REGISTRY_PATH = Path(__file__).resolve().parent.parent / "data" / "gst_registry.csv"

_rows: list[RegistryRow] | None = None


def use_registry(rows: list[RegistryRow] | None) -> None:
    """Test hook: replace the registry with `rows`; None drops the cache (reload from CSV)."""
    global _rows
    _rows = rows


def rows() -> list[RegistryRow]:
    global _rows
    if _rows is None:
        _rows = load_registry(REGISTRY_PATH)
    return _rows


def find_by_gstin(gstin: str | None) -> RegistryRow | None:
    key = norm_id(gstin or "")
    if not key:
        return None
    return next((r for r in rows() if norm_id(r.gstin) == key), None)


def find_by_name_and_pincode(name: str | None, pincode: str | None) -> RegistryRow | None:
    """Best row at this pincode whose legal or trade name scores >= PASS_AT against `name`.
    A tie at the best score is ambiguous and returns None."""
    pin = norm_id(pincode or "")
    if not name or not pin:
        return None
    scored = [(max(name_score(name, r.legal_name), name_score(name, r.trade_name)), r)
              for r in rows() if norm_id(r.pincode) == pin]
    scored = [(s, r) for s, r in scored if s >= PASS_AT]
    if not scored:
        return None
    best = max(s for s, _ in scored)
    top = [r for s, r in scored if s == best]
    return top[0] if len(top) == 1 else None
