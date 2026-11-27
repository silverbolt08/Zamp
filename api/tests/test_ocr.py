import hashlib
import json
from pathlib import Path

import pytest

from vte.ocr import ocr_text, value_in_text

SYNTH = Path(__file__).resolve().parents[1] / "synth_out"
HP = SYNTH / "scenarios" / "HP"
HP_DOCS = ["GST_Certificate.pdf", "cancelled_cheque.pdf", "electricity_bill.pdf", "pan_scan.png"]


def _mime(p: Path) -> str:
    return "application/pdf" if p.suffix == ".pdf" else "image/png"


def _truth(p: Path) -> dict:
    idx = json.loads((SYNTH / "truth_index.json").read_text(encoding="utf-8"))
    return idx[hashlib.sha256(p.read_bytes()).hexdigest()]["fields"]


def test_value_in_text_ignores_spacing():
    assert value_in_text("27 AAPFU 0939F1ZV", "GSTIN: 27AAPFU0939F1ZV")
    assert not value_in_text("29 ABCDE 1234F1Z5", "GSTIN: 27AAPFU0939F1ZV")


def test_value_in_text_confusables():
    assert value_in_text("KMBL0ZPRFK3", "IFSC : KMBLOZPRFK3")
    assert not value_in_text("ABCPK1234E", "PAN: AAPFU0939F and more text")


def test_value_in_text_empty():
    assert not value_in_text("", "abc")
    assert not value_in_text(None, "abc")  # type: ignore[arg-type]


def test_ocr_reads_generated_pan_card():
    p = HP / "pan_scan.png"
    text = ocr_text(p.read_bytes(), "image/png")
    assert value_in_text(_truth(p)["pan"]["value"], text)


@pytest.mark.parametrize("name", HP_DOCS)
def test_ocr_matches_every_truth_field_of_hp_documents(name):
    p = HP / name
    text = ocr_text(p.read_bytes(), _mime(p))
    missing = {k: f["value"] for k, f in _truth(p).items()
               if f.get("value") and not value_in_text(str(f["value"]), text)}
    assert not missing, f"{missing}\nOCR:\n{text}"


def test_value_in_text_one_char_off_gstin_not_found():
    assert not value_in_text("27AAPFU0939F1ZW", "GSTIN: 27AAPFU0939F1ZV")


def test_value_in_text_pincode_inside_longer_digit_run_not_found():
    assert not value_in_text("302022", "A/C 99302022115 IFSC X")
    assert value_in_text("560001", "Bengaluru 560 001")
    assert value_in_text("302022", "Jaipur, Rajasthan - 302022")
