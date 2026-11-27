import io
import random
import shutil
from datetime import date

import pytesseract
import pytest
from PIL import Image
from pypdf import PdfReader

from synth.doc_layouts.kit import BANKS_EU, BANKS_IN
from synth.documents import printed_values, render, truth_for
from synth.ids import make_account_number, make_gstin, make_iban, make_ifsc, make_pan
from synth.vendors import DocSpec, VendorSpec
from vte.llm.schemas import FIELDS_BY_TYPE
from vte.models import DocType

_TESS = shutil.which("tesseract") or r"C:\Program Files\Tesseract-OCR\tesseract.exe"
pytesseract.pytesseract.tesseract_cmd = _TESS

INDIA_TYPES = [DocType.GST_CERTIFICATE, DocType.PAN_CARD, DocType.BANK_PROOF,
               DocType.ADDRESS_PROOF]


def _india_vendor() -> VendorSpec:
    rng = random.Random(7)
    pan = make_pan(rng, "C")
    return VendorSpec(
        company_name="Kaveri Packaging", legal_name="Kaveri Packaging Private Limited",
        trade_name="Kaveri Packaging", country="IN", pan=pan,
        gstin=make_gstin(rng, "29", pan), bank_account=make_account_number(rng),
        ifsc=make_ifsc(rng, "BCBL"), account_holder_name="Kaveri Packaging Private Limited",
        address="Plot 42, 2nd Cross, Peenya Industrial Area Phase 2, Bengaluru, Karnataka",
        pincode="560058", phone="+91 80 4123 5678", email="accounts@kaveripack.example",
        signatory_name="Ramesh Iyer",
    )


def _eu_vendor() -> VendorSpec:
    rng = random.Random(8)
    return VendorSpec(
        company_name="Nordlicht Maschinen", legal_name="Nordlicht Maschinenbau GmbH",
        trade_name="Nordlicht Maschinen", country="DE", vat_number="DE287654321",
        iban=make_iban(rng, "DE"), account_holder_name="Nordlicht Maschinenbau GmbH",
        address="Hafenstrasse 17, 20457 Hamburg", pincode="20457",
        phone="+49 40 1234 5678", email="buchhaltung@nordlicht.example",
        signatory_name="Katrin Vogel",
    )


def _pdf_text(data: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages)


def _ocr_upright(img: Image.Image) -> str:
    osd = pytesseract.image_to_osd(img, output_type=pytesseract.Output.DICT)
    upright = img.rotate(-osd["rotate"], expand=True, fillcolor="white")
    return pytesseract.image_to_string(upright)


def test_pdf_contains_printed_values():
    v = _india_vendor()
    doc = DocSpec(doc_type=DocType.GST_CERTIFICATE, issued_on=date(2024, 3, 14))
    data = render(doc, v)
    assert data.startswith(b"%PDF")
    text = _pdf_text(data)
    assert v.gstin in text
    assert v.legal_name in text


def test_png_rotated_and_ocr_readable():
    v = _india_vendor()
    doc = DocSpec(doc_type=DocType.PAN_CARD, issued_on=date(2019, 6, 2), fmt="png", rotate=90)
    data = render(doc, v)
    assert data.startswith(b"\x89PNG")
    img = Image.open(io.BytesIO(data))
    upright = Image.open(io.BytesIO(render(doc.model_copy(update={"rotate": 0}), v)))
    assert img.size == (upright.height, upright.width)  # turned onto its side
    text = _ocr_upright(img)
    assert v.pan in text.replace(" ", "")


def test_edited_metadata():
    v = _india_vendor()
    doc = DocSpec(doc_type=DocType.BANK_PROOF, issued_on=date(2025, 1, 10),
                  edited_with="Adobe Photoshop 25.0")
    meta = PdfReader(io.BytesIO(render(doc, v))).metadata
    assert meta.producer == "Adobe Photoshop 25.0"
    assert meta.creator == "Adobe Photoshop 25.0"
    assert meta.modification_date > meta.creation_date
    assert (meta.modification_date - meta.creation_date).days == 30


def test_unedited_pdf_is_deterministic_and_dated_from_issue():
    v = _india_vendor()
    doc = DocSpec(doc_type=DocType.ADDRESS_PROOF, issued_on=date(2025, 8, 1), layout=1)
    a, b = render(doc, v), render(doc, v)
    assert a == b
    meta = PdfReader(io.BytesIO(a)).metadata
    assert meta.creation_date.date() == date(2025, 8, 1)
    assert meta.modification_date == meta.creation_date


@pytest.mark.parametrize("layout", [0, 1, 2])
@pytest.mark.parametrize("doc_type", INDIA_TYPES + [DocType.VAT_CERTIFICATE])
def test_every_layout_prints_every_truth_value(doc_type, layout):
    v = _eu_vendor() if doc_type == DocType.VAT_CERTIFICATE else _india_vendor()
    doc = DocSpec(doc_type=doc_type, issued_on=date(2024, 11, 5), layout=layout)
    text = " ".join(_pdf_text(render(doc, v)).split())
    truth = truth_for(doc, v)
    assert set(truth.fields) == set(FIELDS_BY_TYPE[doc_type])
    for name, f in truth.fields.items():
        if f.value is not None:
            assert f.value in text, (name, f.value)
    assert "SYNTHETIC TEST DOCUMENT" in text


def test_layouts_differ():
    v = _india_vendor()
    out = {render(DocSpec(doc_type=DocType.GST_CERTIFICATE, issued_on=date(2024, 1, 1),
                          layout=i), v) for i in range(3)}
    assert len(out) == 3


def test_truth_respects_overrides_and_applicability():
    v = _india_vendor()
    doc = DocSpec(doc_type=DocType.BANK_PROOF, issued_on=date(2025, 2, 1),
                  values={"account_holder_name": "Kaveri Packers"})
    t = truth_for(doc, v)
    assert t.doc_type == DocType.BANK_PROOF
    assert t.issued_on == date(2025, 2, 1)
    assert t.fields["account_holder_name"].value == "Kaveri Packers"
    assert t.fields["account_number"].value == v.bank_account
    assert t.fields["iban"].value is None  # no IBAN on an Indian cheque
    assert t.fields["ifsc"].confidence == 0.95
    assert "Kaveri Packers" in _pdf_text(render(doc, v))

    eu = truth_for(DocSpec(doc_type=DocType.BANK_PROOF, issued_on=date(2025, 2, 1)), _eu_vendor())
    assert eu.fields["iban"].value == _eu_vendor().iban
    assert eu.fields["ifsc"].value is None


def test_blur_lowers_confidence():
    v = _india_vendor()
    doc = DocSpec(doc_type=DocType.PAN_CARD, issued_on=date(2020, 1, 1), fmt="png", blur=3)
    assert all(f.confidence == 0.4 for f in truth_for(doc, v).fields.values())


def test_omitted_doc_cannot_be_rendered():
    v = _india_vendor()
    doc = DocSpec(doc_type=DocType.PAN_CARD, issued_on=date(2020, 1, 1), omit=True)
    with pytest.raises(ValueError):
        render(doc, v)


def test_printed_values_defaults_from_form():
    v = _india_vendor()
    gst = printed_values(DocSpec(doc_type=DocType.GST_CERTIFICATE, issued_on=date(2024, 3, 14)), v)
    assert gst["gstin"] == v.gstin and gst["pincode"] == "560058"
    assert gst["registration_date"] == "14/03/2024"
    pan = printed_values(DocSpec(doc_type=DocType.PAN_CARD, issued_on=date(2024, 3, 14)), v)
    assert pan == {"pan": v.pan, "name": v.legal_name.upper()}  # PAN cards print capitals


# --- truth == page: suppression, layout applicability, no contradicting form values ----

def _text(data: bytes) -> str:
    return " ".join(_pdf_text(data).split())


def _other_india() -> VendorSpec:
    rng = random.Random(99)
    pan = make_pan(rng, "F")
    return VendorSpec(
        company_name="Narmada Textiles", legal_name="Narmada Textiles LLP",
        trade_name="Narmada Fabrics", country="IN", pan=pan, gstin=make_gstin(rng, "24", pan),
        bank_account=make_account_number(rng), ifsc=make_ifsc(rng, "SUBK"),
        account_holder_name="Narmada Textiles LLP", address="88, Ring Road, Surat, Gujarat",
        pincode="395002", phone="+91 261 400 1000", email="a@narmada.example",
        signatory_name="Hetal Shah",
    )


def _other_eu() -> VendorSpec:
    rng = random.Random(98)
    return VendorSpec(
        company_name="Elbtal Logistik", legal_name="Elbtal Logistik KG", trade_name="Elbtal",
        country="DE", vat_number="DE111222333", iban=make_iban(rng, "DE"),
        account_holder_name="Elbtal Logistik KG", address="Ufer 3, 01067 Dresden",
        pincode="01067", phone="+49 351 0000", email="a@elbtal.example", signatory_name="J. Rau",
    )


_NO_LEAK_CHECK = {"registration_date", "document_date", "country", "bank_name"}


@pytest.mark.parametrize("layout", [0, 1, 2])
@pytest.mark.parametrize("doc_type", INDIA_TYPES + [DocType.VAT_CERTIFICATE])
def test_overrides_replace_form_values_everywhere(doc_type, layout):
    """Override every field with another vendor's value: the page shows the overrides and
    never the form value it replaced (no 'For <form name>' next to an overridden name)."""
    eu = doc_type == DocType.VAT_CERTIFICATE
    v, other = (_eu_vendor(), _other_eu()) if eu else (_india_vendor(), _other_india())
    base = DocSpec(doc_type=doc_type, issued_on=date(2024, 11, 5), layout=layout)
    original = printed_values(base, v)
    replacement = {k: val for k, val in printed_values(base, other).items() if val}
    doc = base.model_copy(update={"values": replacement})
    text = _text(render(doc, v))
    truth = truth_for(doc, v)
    for name, f in truth.fields.items():
        if f.value is not None:
            assert f.value in text, (name, f.value)
        if name not in _NO_LEAK_CHECK and original[name] and original[name] != f.value:
            assert original[name].lower() not in text.lower(), (name, original[name])


@pytest.mark.parametrize("layout", [0, 1, 2])
@pytest.mark.parametrize("vendor_fn", [_india_vendor, _eu_vendor])
def test_suppressed_bank_name_is_left_off_the_page(vendor_fn, layout):
    v = vendor_fn()
    doc = DocSpec(doc_type=DocType.BANK_PROOF, issued_on=date(2025, 2, 1), layout=layout,
                  values={"bank_name": ""})
    assert truth_for(doc, v).fields["bank_name"].value is None
    text = _text(render(doc, v))
    assert not any(n in text for n in BANKS_IN + list(BANKS_EU.values()))


@pytest.mark.parametrize(("vendor_fn", "overrides", "layout", "printed"), [
    (_india_vendor, {"iban": "DE89370400440532013000"}, 0, False),  # cheque: no IBAN
    (_india_vendor, {"iban": "DE89370400440532013000"}, 1, True),
    (_india_vendor, {"iban": "DE89370400440532013000"}, 2, True),
    (_eu_vendor, {"ifsc": "BCBL0ABC123", "account_number": "998877665544"}, 0, False),  # RIB
    (_eu_vendor, {"ifsc": "BCBL0ABC123", "account_number": "998877665544"}, 1, True),
    (_eu_vendor, {"ifsc": "BCBL0ABC123", "account_number": "998877665544"}, 2, True),
])
def test_override_of_field_layout_cannot_print(vendor_fn, overrides, layout, printed):
    """Truth and page agree: an override the layout cannot print is absent from both."""
    v = vendor_fn()
    doc = DocSpec(doc_type=DocType.BANK_PROOF, issued_on=date(2025, 2, 1), layout=layout,
                  values=overrides)
    truth = truth_for(doc, v)
    text = _text(render(doc, v))
    for name, value in overrides.items():
        assert (truth.fields[name].value == value) is printed, name
        assert (truth.fields[name].value is None) is not printed, name
        assert (value in text) is printed, name
