"""Every clear generated document must let OCR confirm every truth field.

A field OCR cannot confirm is capped at 0.5 confidence and sent to staff review, so a single
misread ID on a clean demo document flips its scenario's outcome. Intentionally blurred
documents (any truth field below the confidence threshold) are excluded.
"""
import hashlib
import json
from pathlib import Path

import pytest

from vte.checks.formats import norm_id
from vte.checks.intake import _ID_FIELDS, CONFIDENCE_THRESHOLD
from vte.ocr import ocr_text, value_in_text

SYNTH = Path(__file__).resolve().parents[1] / "synth_out"
_INDEX = json.loads((SYNTH / "truth_index.json").read_text(encoding="utf-8"))
_FAILS: dict[str, int] = {}


def _truth(p: Path) -> dict | None:
    return _INDEX.get(hashlib.sha256(p.read_bytes()).hexdigest())


def _clear_docs() -> list[Path]:
    out = []
    for p in sorted([*(SYNTH / "scenarios").rglob("*"), *(SYNTH / "eval").rglob("*")]):
        if not p.is_file() or p.suffix.lower() not in (".pdf", ".png", ".jpg", ".jpeg"):
            continue
        t = _truth(p)
        assert t is not None, f"{p} missing from truth_index.json"
        if all(f["confidence"] >= CONFIDENCE_THRESHOLD for f in t["fields"].values()):
            out.append(p)
    return out


DOCS = _clear_docs()


def _mime(p: Path) -> str:
    return "application/pdf" if p.suffix.lower() == ".pdf" else "image/png"


@pytest.fixture(scope="module", autouse=True)
def _summary(request):
    yield
    tr = request.config.pluginmanager.get_plugin("terminalreporter")
    total = sum(_FAILS.values())
    line = f"OCR corpus: {total} failing (doc, field) pairs across {len(_FAILS)} documents"
    if tr is not None:
        tr.write_line("")
        tr.write_line(line)
        for doc, n in sorted(_FAILS.items()):
            tr.write_line(f"  {doc}: {n}")


def test_corpus_is_not_empty():
    assert len(DOCS) > 100  # scenarios + eval, minus the intentionally blurred PAN


@pytest.mark.parametrize("path", DOCS, ids=[p.relative_to(SYNTH).as_posix() for p in DOCS])
def test_every_clear_document_confirms_every_field(path: Path):
    text = ocr_text(path.read_bytes(), _mime(path))
    missing = {}
    for name, f in _truth(path)["fields"].items():
        value = f.get("value")
        if not value:
            continue
        probe = norm_id(str(value)) if name in _ID_FIELDS else str(value)
        if not value_in_text(probe, text):
            missing[name] = value
    if missing:
        _FAILS[path.relative_to(SYNTH).as_posix()] = len(missing)
    assert not missing, f"{path.relative_to(SYNTH).as_posix()}: unconfirmed {missing}\nOCR:\n{text}"
