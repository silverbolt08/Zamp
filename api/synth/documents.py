"""Render synthetic vendor documents (PDF/PNG) and the ground truth of what they print.

Layout drawing lives in `synth.doc_layouts` (one module per document type); this module
resolves the printed values, assembles the PDF, applies scan effects and metadata edits.
"""
import io
from datetime import datetime, timedelta, timezone

import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from PIL.PngImagePlugin import PngInfo
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

from synth.doc_layouts import LAYOUTS, TITLES, printable_fields
from synth.doc_layouts.kit import bank_name_for, fmt_date
from synth.vendors import DocSpec, VendorSpec
from vte.llm.schemas import FIELDS_BY_TYPE, ExtractedField, Extraction
from vte.models import DocType

PNG_DPI = 200
CONFIDENCE = 0.95
BLURRED_CONFIDENCE = 0.4
EDIT_DELAY = timedelta(days=30)
# PAN cards print the holder's name in capitals; the truth reflects what is printed.
_PRINTED_UPPER = {DocType.PAN_CARD: ("name",)}


def _defaults(doc: DocSpec, v: VendorSpec) -> dict[str, str | None]:
    t = doc.doc_type
    if t == DocType.GST_CERTIFICATE:
        return {"gstin": v.gstin, "legal_name": v.legal_name, "trade_name": v.trade_name,
                "address": v.address, "pincode": v.pincode,
                "registration_date": fmt_date(doc.issued_on, v.country)}
    if t == DocType.PAN_CARD:
        return {"pan": v.pan, "name": v.legal_name}
    if t == DocType.BANK_PROOF:
        return {"account_number": v.bank_account, "ifsc": v.ifsc, "iban": v.iban,
                "account_holder_name": v.account_holder_name, "bank_name": bank_name_for(v)}
    if t == DocType.ADDRESS_PROOF:
        return {"name": v.legal_name, "address": v.address, "pincode": v.pincode,
                "document_date": fmt_date(doc.issued_on, v.country)}
    if t == DocType.VAT_CERTIFICATE:
        return {"vat_number": v.vat_number, "legal_name": v.legal_name, "country": v.country,
                "address": v.address}
    raise ValueError(f"cannot render {t}")


def printed_values(doc: DocSpec, vendor: VendorSpec) -> dict[str, str | None]:
    """Every field of the doc type -> the string printed on the document (None = absent).

    This is the single source of truth: layouts draw only these values, and truth_for
    reports them. Fields the chosen layout cannot print (e.g. an IBAN on an Indian cheque)
    are None even when overridden.
    """
    vals = _defaults(doc, vendor)
    unknown = set(doc.values) - set(FIELDS_BY_TYPE[doc.doc_type])
    if unknown:
        raise ValueError(f"unknown fields for {doc.doc_type.value}: {sorted(unknown)}")
    vals.update(doc.values)
    can_print = printable_fields(doc.doc_type, doc.layout, vendor)
    out = {k: (vals.get(k) or None) if can_print is None or k in can_print else None
           for k in FIELDS_BY_TYPE[doc.doc_type]}
    for k in _PRINTED_UPPER.get(doc.doc_type, ()):
        out[k] = out[k] and out[k].upper()
    return out


def truth_for(doc: DocSpec, vendor: VendorSpec) -> Extraction:
    conf = BLURRED_CONFIDENCE if doc.blur >= 3 else CONFIDENCE
    fields = {k: ExtractedField(value=val, confidence=conf)
              for k, val in printed_values(doc, vendor).items()}
    return Extraction(doc_type=doc.doc_type, fields=fields, issued_on=doc.issued_on)


def _created_at(doc: DocSpec, vendor: VendorSpec) -> datetime:
    tz = timezone(timedelta(hours=5, minutes=30)) if vendor.country == "IN" \
        else timezone(timedelta(hours=1))
    d = doc.issued_on
    return datetime(d.year, d.month, d.day, 10, 30, 0, tzinfo=tz)


def _pdf_date(dt: datetime) -> str:
    off = dt.utcoffset() or timedelta(0)
    sign = "+" if off >= timedelta(0) else "-"
    mins = abs(int(off.total_seconds())) // 60
    return f"D:{dt:%Y%m%d%H%M%S}{sign}{mins // 60:02d}'{mins % 60:02d}'"


def _render_pdf(doc: DocSpec, vendor: VendorSpec) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, invariant=1, pageCompression=1)
    stamp = _pdf_date(_created_at(doc, vendor))
    c.setDateFormatter(lambda *_: stamp)
    c.setTitle(TITLES[doc.doc_type])
    c.setAuthor(vendor.legal_name if doc.doc_type == DocType.ADDRESS_PROOF else "")
    LAYOUTS[doc.doc_type][doc.layout](c, printed_values(doc, vendor), vendor, doc)
    c.showPage()
    c.save()
    return buf.getvalue()


def _edit_metadata(pdf: bytes, tool: str) -> bytes:
    reader = PdfReader(io.BytesIO(pdf))
    created = reader.metadata.creation_date
    writer = PdfWriter(clone_from=reader)
    writer.add_metadata({"/Producer": tool, "/Creator": tool,
                         "/ModDate": _pdf_date(created + EDIT_DELAY)})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _to_png(pdf: bytes, doc: DocSpec) -> bytes:
    page = pdfium.PdfDocument(pdf)[0]
    img = page.render(scale=PNG_DPI / 72).to_pil().convert("RGB")
    if doc.rotate:
        img = img.rotate(doc.rotate, expand=True, fillcolor="white",
                         resample=Image.Resampling.BICUBIC)
    if doc.blur:
        img = img.filter(ImageFilter.GaussianBlur(doc.blur))
    info = PngInfo()
    if doc.edited_with:
        info.add_text("Software", doc.edited_with)
    out = io.BytesIO()
    img.save(out, format="PNG", pnginfo=info, dpi=(PNG_DPI, PNG_DPI))
    return out.getvalue()


def render(doc: DocSpec, vendor: VendorSpec) -> bytes:
    if doc.omit:
        raise ValueError("omitted document: the vendor never uploaded it")
    pdf = _render_pdf(doc, vendor)
    if doc.fmt == "png":
        return _to_png(pdf, doc)
    if doc.edited_with:
        pdf = _edit_metadata(pdf, doc.edited_with)
    return pdf
