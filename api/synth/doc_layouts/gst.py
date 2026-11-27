"""GST registration certificate (Form GST REG-06 style) - three layouts."""
from datetime import timedelta

from reportlab.lib.colors import HexColor, white

from synth.doc_layouts.kit import (
    GREY,
    LIGHT,
    STAMP_BLUE,
    H,
    Pen,
    W,
    city_of,
    constitution,
    digits,
    fmt_date,
    rng_for,
    state_of,
)

NOTE = ("Note: The registration certificate is required to be prominently displayed at all "
        "places of business in the State.")


def _common(v, vendor, doc):
    rng = rng_for("gst", vendor.legal_name, doc.issued_on)
    approved = doc.issued_on - timedelta(days=rng.randint(2, 9))
    addr = ", ".join(x for x in (v["address"], v["pincode"]) if x)
    city = city_of(vendor.address)
    return {
        "addr": addr,
        "state": state_of(vendor.address),
        "issued": fmt_date(doc.issued_on),
        "approved": fmt_date(approved),
        "office": f"{city} Central Range - {rng.choice(['I', 'II', 'III', 'IV', 'VII'])}",
        "arn": f"AA{(v['gstin'] or '29')[:2]}{doc.issued_on:%m%y}{digits(rng, 7)}",
        "constitution": constitution(v["legal_name"] or vendor.legal_name),
    }


def _rows(v, k):
    return [
        ("1. Legal Name", v["legal_name"]),
        ("2. Trade Name, if any", v["trade_name"]),
        ("3. Additional trade names, if any", "Not Applicable"),
        ("4. Constitution of Business", k["constitution"]),
        ("5. Address of Principal Place of Business", k["addr"]),
        ("6. Date of Liability", v["registration_date"]),
        ("7. Date of Validity", f"From {v['registration_date'] or ''}   To  Not Applicable"),
        ("8. Type of Registration", "Regular"),
    ]


def _authority_rows(k):
    return [("Signature", "Digitally signed"), ("Name", "Goods and Services Tax Network"),
            ("Designation", "Assistant Commissioner"), ("Jurisdictional Office", k["office"])]


def _annex_b(p, x, y, vendor, k, size=9, width=475):
    p.text(x, y, "Annexure B", "Helvetica-Bold", size + 1)
    p.text(x, y - 14, "Details of Managing / Authorized Partners / Karta", "Helvetica", size)
    return p.table(x, y - 22, [w * width for w in (0.09, 0.38, 0.3, 0.23)], [
        ["Sl No", "Name", "Designation/Status", "Resident of State"],
        ["1", vendor.signatory_name, "Director" if "Company" in k["constitution"]
         else "Partner", k["state"]],
    ], size=size)


def _dsc_box(p, x, y, issued_on):
    p.rect(x, y, 190, 52, stroke=HexColor("#2E7D32"), lw=1)
    p.text(x + 8, y + 38, "Signature Not Verified", "Helvetica-Bold", 9, HexColor("#2E7D32"))
    p.text(x + 8, y + 25, "Digitally signed by DS GOODS AND", "Helvetica", 7.5)
    p.text(x + 8, y + 15, "SERVICES TAX NETWORK", "Helvetica", 7.5)
    p.text(x + 8, y + 5, f"Date: {issued_on:%Y.%m.%d} 10:30:00 IST", "Helvetica", 7.5)


def layout_form(c, v, vendor, doc):
    """Official grid form: centred header, two-column bordered table, DSC box."""
    p, k = Pen(c), _common(v, vendor, doc)
    y = H - 60
    for s, f, size in (("Government of India", "Helvetica-Bold", 12),
                       ("Form GST REG-06", "Helvetica-Bold", 11),
                       ("[See Rule 10(1)]", "Helvetica", 9),
                       ("Registration Certificate", "Helvetica-Bold", 13)):
        p.text(W / 2, y, s, f, size, align="center")
        y -= size + 7
    y -= 8
    p.text(60, y, "Registration Number :", "Helvetica-Bold", 11)
    p.text(185, y, v["gstin"] or "", "Helvetica-Bold", 11)
    y = p.kv(60, y - 12, _rows(v, k), 215, 260, size=9.5, grid=True)
    p.text(64, y - 14, "9. Particulars of Approving Authority", "Helvetica-Bold", 9.5)
    y = p.kv(60, y - 20, _authority_rows(k), 215, 260, size=9.5, grid=True,
             label_font="Helvetica")
    y = p.kv(60, y, [("10. Date of issue of Certificate", k["issued"])], 215, 260,
             size=9.5, grid=True)
    y = p.lines(60, y - 18, NOTE, 475, size=8.5)
    _dsc_box(p, 345, y - 64, doc.issued_on)
    y = p.lines(60, y - 4, "This is a system generated digitally signed Registration "
                "Certificate issued based on the approval of application granted on "
                f"{k['approved']} by the jurisdictional authority.", 270, size=8.5)
    _annex_b(p, 60, y - 80, vendor, k)
    p.footer()


def layout_attested_copy(c, v, vendor, doc):
    """Typed label-value certificate in Times, attested by the vendor with seal."""
    p, k = Pen(c), _common(v, vendor, doc)
    y = H - 64
    p.text(56, y, "FORM GST REG-06", "Times-Bold", 17)
    p.text(W - 56, y, "[See Rule 10(1)]", "Times-Italic", 10, align="right")
    p.hline(56, W - 56, y - 8, lw=1.4)
    p.text(56, y - 26, "Government of India", "Times-Roman", 11)
    p.text(56, y - 48, "REGISTRATION CERTIFICATE", "Times-Bold", 14)
    p.text(56, y - 74, "Registration Number", "Times-Roman", 11)
    # The GSTIN is typed in Helvetica-Bold like the other layouts: Tesseract reads Times-Bold
    # "09" as "OO", which would leave the ID unconfirmed on an otherwise clean certificate.
    p.text(200, y - 74, ":  " + (v["gstin"] or ""), "Helvetica-Bold", 12)
    y = p.kv(52, y - 88, _rows(v, k), 200, 290, size=11, font="Times-Roman",
             label_font="Times-Roman")
    p.text(56, y - 16, "9. Particulars of Approving Authority", "Times-Roman", 11)
    y -= 10
    y = p.kv(70, y - 4, _authority_rows(k), 182, 290, size=10, font="Times-Roman",
             label_font="Times-Italic")
    y = p.kv(52, y - 4, [("10. Date of issue of Certificate", k["issued"])], 200, 290,
             size=11, font="Times-Roman", label_font="Times-Roman")
    y = p.lines(56, y - 12, NOTE, 480, "Times-Italic", 9.5)
    p.text(56, y - 20, "Annexure A : Details of Additional Places of Business - Nil",
           "Times-Roman", 10)
    y = _annex_b(p, 56, y - 48, vendor, k, width=W - 112)
    # vendor's attestation
    p.box_stamp(64, y - 80, ["CERTIFIED TRUE COPY"], STAMP_BLUE, 11, angle=4)
    # vendor's own attestation: the name is the printed legal_name (truth), not the form's
    p.stamp(300, y - 90, 40, (v["legal_name"] or "Authorised Signatory")[:34],
            [city_of(vendor.address).upper()])
    if v["legal_name"]:
        p.text(W - 70, y - 50, f"For {v['legal_name']}", "Times-Bold", 10, align="right")
    p.signature(W - 190, y - 92, 110, vendor.signatory_name)
    p.text(W - 70, y - 112, "Authorised Signatory", "Times-Roman", 10, align="right")
    p.footer()


def layout_portal_print(c, v, vendor, doc):
    """Browser print-out of the portal copy: banded header, shaded table, QR."""
    p, k = Pen(c), _common(v, vendor, doc)
    teal = HexColor("#16465C")
    p.text(30, H - 18, f"{k['issued']}, 10:42", "Helvetica", 7, GREY)
    p.text(W - 30, H - 18, "Page 1 of 1", "Helvetica", 7, GREY, align="right")
    p.rect(30, H - 92, W - 60, 62, stroke=None, fill=teal)
    p.text(46, H - 56, "Goods and Services Tax", "Helvetica-Bold", 16, white)
    p.text(46, H - 76, "Government of India  |  Form GST REG-06  [See Rule 10(1)]",
           "Helvetica", 9, white)
    p.fake_qr(W - 100, H - 88, 54, v["gstin"])
    p.text(W / 2, H - 118, "REGISTRATION CERTIFICATE", "Helvetica-Bold", 12, teal,
           align="center")
    p.rect(30, H - 172, 300, 40, stroke=teal)
    p.text(40, H - 148, "Registration Number", "Helvetica", 8, GREY)
    p.text(40, H - 165, v["gstin"] or "", "Helvetica-Bold", 13)
    p.rect(340, H - 172, W - 370, 40, stroke=teal)
    p.text(350, H - 148, "Application Reference Number (ARN)", "Helvetica", 8, GREY)
    p.text(350, H - 165, k["arn"], "Helvetica-Bold", 10)
    y = p.kv(30, H - 186, _rows(v, k), 200, W - 260, size=9, shade=LIGHT,
             label_font="Helvetica")
    p.text(30, y - 18, "9. Particulars of Approving Authority", "Helvetica-Bold", 9.5, teal)
    y = p.table(30, y - 26, [130, 130, 130, W - 450], [
        ["Signature", "Name", "Designation", "Jurisdictional Office"],
        ["Digitally signed", "GST Network", "Asst. Commissioner", k["office"]],
    ], size=8)
    y = p.kv(30, y - 8, [("10. Date of issue of Certificate", k["issued"])], 200, W - 260,
             size=9, shade=LIGHT, label_font="Helvetica")
    y = p.lines(30, y - 14, NOTE, W - 60, size=8, color=GREY)
    _dsc_box(p, W - 220, y - 60, doc.issued_on)
    _annex_b(p, 30, y - 110, vendor, k, size=8.5, width=W - 60)
    p.footer()


LAYOUTS = [layout_form, layout_attested_copy, layout_portal_print]
