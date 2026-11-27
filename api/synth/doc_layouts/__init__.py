"""Per-document-type page layouts. Each layout draws one page onto a reportlab canvas:
`layout(canvas, printed_values, vendor, doc_spec) -> None`."""
from synth.doc_layouts import address, bank, gst, pan, vat
from vte.models import DocType

LAYOUTS = {
    DocType.GST_CERTIFICATE: gst.LAYOUTS,
    DocType.PAN_CARD: pan.LAYOUTS,
    DocType.BANK_PROOF: bank.LAYOUTS,
    DocType.ADDRESS_PROOF: address.LAYOUTS,
    DocType.VAT_CERTIFICATE: vat.LAYOUTS,
}

TITLES = {
    DocType.GST_CERTIFICATE: "GST REG-06 Registration Certificate",
    DocType.PAN_CARD: "PAN Card",
    DocType.BANK_PROOF: "Bank Account Proof",
    DocType.ADDRESS_PROOF: "Address Proof",
    DocType.VAT_CERTIFICATE: "VAT Registration Confirmation",
}


def printable_fields(doc_type: DocType, layout: int, vendor) -> set[str] | None:
    """Fields the chosen layout can print; None means every field of the doc type."""
    if doc_type == DocType.BANK_PROOF:
        return bank.printable(layout, vendor)
    return None
