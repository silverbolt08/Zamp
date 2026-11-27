"""Bank proof - cancelled cheque / IBAN confirmation, bank letter, statement first page."""
from datetime import timedelta

from reportlab.lib.colors import Color, HexColor, white

from synth.doc_layouts.kit import (
    GREY,
    LIGHT,
    STAMP_BLUE,
    H,
    Pen,
    W,
    city_of,
    digits,
    fmt_date,
    money,
    rng_for,
)

BRAND = {"Bharat Commerce Bank": "#0B4F8A", "Deccan Co-operative Bank": "#7A1F2B",
         "Sahyadri Urban Bank": "#1E6B3A", "Konkan Mercantile Bank": "#5B3C88",
         "Nordhafen Handelsbank AG": "#0D3B66", "Banque Solenne": "#7B2D26",
         "Polderland Handelsbank N.V.": "#E07A1F"}
CARE = {"IN": "1800 000 0000", "DE": "+49 40 0000 0000", "FR": "+33 1 00 00 00 00",
        "NL": "+31 20 000 0000"}
EU_TITLE = {"DE": ("IBAN-Bestätigung / Bankverbindung", "Kontoinhaber"),
            "FR": ("Relevé d'Identité Bancaire (RIB)", "Titulaire du compte"),
            "NL": ("Bankverklaring / IBAN-bevestiging", "Rekeninghouder")}


def printable(layout: int, vendor) -> set[str] | None:
    """Fields this layout can print (None = all). A cheque has no IBAN; a RIB no IFSC."""
    if layout == 0:
        common = {"account_holder_name", "bank_name"}
        return common | ({"account_number", "ifsc"} if vendor.country == "IN" else {"iban"})
    return None


def _ctx(v, vendor, doc):
    bank = v["bank_name"] or ""  # suppressed bank name -> left off the page
    rng = rng_for("bank", vendor.legal_name, doc.issued_on, bank)
    initials = "".join(w[0] for w in bank.replace("-", " ").split() if w[0].isupper())[:3]
    city = city_of(vendor.address)
    india = vendor.country == "IN"
    return {
        "bank": bank, "rng": rng, "initials": initials, "city": city, "india": india,
        "color": HexColor(BRAND.get(bank, "#0B4F8A")),
        "seal": (bank or "Authorised Signatory")[:28],
        "branch": _branch(vendor.address, city) if india else f"{city} Main Branch",
        "bic": f"{initials[:2].ljust(2, 'X')}BK{vendor.country}{'MM' if india else 'HH'}XXX",
        "micr": f"{vendor.pincode[:3]}{digits(rng, 3)}{digits(rng, 3)}",
        "cur": "Rs." if india else "EUR",
        "care": CARE.get(vendor.country, CARE["IN"]),
        "opened": fmt_date(doc.issued_on - timedelta(days=rng.randint(400, 3000)),
                           vendor.country),
        "date": fmt_date(doc.issued_on, vendor.country),
    }


def _branch(address: str, city: str) -> str:
    parts = [x.strip() for x in address.split(",")]
    loc = parts[-3] if len(parts) >= 3 else city
    return f"{loc} Branch, {city}" if loc != city else f"{city} Main Branch"


def _account_rows(v, k):
    rows = [("Account Holder Name", v["account_holder_name"])]
    if v["account_number"]:
        rows.append(("Account Number", v["account_number"]))
    if v["iban"]:
        rows.append(("IBAN", v["iban"]))
    rows.append(("Account Type", "Current Account"))
    if v["ifsc"]:
        rows += [("IFSC Code", v["ifsc"]), ("MICR Code", k["micr"])]
    else:
        rows.append(("BIC / SWIFT", k["bic"]))
    rows += [("Branch", k["branch"]), ("Account Opened On", k["opened"])]
    return rows


def _letterhead(p, k, title_right=None):
    p.logo_mark(50, H - 92, 44, k["color"], k["initials"])
    p.text(104, H - 62, k["bank"], "Helvetica-Bold", 18, k["color"])
    p.text(104, H - 78, f"{k['branch']}  |  Customer care {k['care']}", "Helvetica", 8, GREY)
    p.hline(50, W - 50, H - 102, lw=2, color=k["color"])


def _cheque(p, v, vendor, k):
    """Drawn in cheque units (576 x 264)."""
    c = p.c
    p.rect(0, 0, 576, 264, stroke=HexColor("#7F9F7A"), fill=HexColor("#EEF5EA"), lw=0.8)
    c.saveState()
    clip = c.beginPath()
    clip.rect(0, 0, 576, 264)
    c.clipPath(clip, stroke=0, fill=0)
    c.setStrokeColor(HexColor("#DCE9D6"))
    c.setLineWidth(0.5)
    for i in range(-18, 264, 6):
        c.line(0, i, 576, i + 18)
    c.restoreState()
    p.logo_mark(16, 222, 30, k["color"], k["initials"])
    p.text(54, 238, k["bank"], "Helvetica-Bold", 14, k["color"])
    p.text(54, 226, k["branch"], "Helvetica", 7.5)
    p.text(54, 214, f"IFSC : {v['ifsc'] or ''}", "Helvetica-Bold", 8.5)
    p.text(410, 244, "Date", "Helvetica", 7)
    for i in range(8):
        p.rect(432 + i * 17, 236, 17, 17, lw=0.5)
    p.text(16, 186, "Pay", "Helvetica", 9)
    p.hline(40, 520, 186, lw=0.5)
    p.text(560, 186, "or Bearer", "Helvetica", 7, align="right")
    p.text(16, 158, "Rupees", "Helvetica", 9)
    p.hline(56, 420, 158, lw=0.5)
    p.hline(16, 420, 136, lw=0.5)
    p.rect(436, 132, 124, 30, lw=0.8)
    p.text(442, 143, "Rs.", "Helvetica-Bold", 10)
    p.rect(16, 92, 230, 24, lw=0.8, fill=white)
    p.text(22, 100, f"A/c No.  {v['account_number'] or ''}", "Helvetica-Bold", 10.5)
    p.text(252, 100, "CURRENT ACCOUNT", "Helvetica", 7)
    p.text(560, 98, f"For {v['account_holder_name'] or ''}", "Helvetica-Bold", 8,
           align="right")
    p.text(560, 50, "Authorised Signatory", "Helvetica", 7, align="right")
    p.text(16, 58, "Please sign above", "Helvetica", 6, GREY)
    chq = digits(k["rng"], 6)
    p.text(120, 16, f'"{chq}"  {k["micr"]}:  {digits(k["rng"], 6)}"  29', "Courier-Bold", 12)
    # cancellation
    c.saveState()
    c.setStrokeColor(Color(0.1, 0.1, 0.35, alpha=0.85))
    c.setFillColor(Color(0.1, 0.1, 0.35, alpha=0.85))
    c.setLineWidth(2)
    c.translate(340, 178)
    c.rotate(14)
    c.line(-150, 18, 160, 18)
    c.line(-140, -22, 190, -22)
    c.setFont("Helvetica-BoldOblique", 30)
    c.drawCentredString(0, -12, "CANCELLED")
    c.restoreState()


def _rib(p, v, vendor, k):
    title, holder_label = EU_TITLE.get(vendor.country, EU_TITLE["DE"])
    iban = v["iban"] or ""
    _letterhead(p, k)
    p.text(50, H - 140, title, "Helvetica-Bold", 15)
    p.text(50, H - 156, "Bank account details / IBAN confirmation", "Helvetica-Oblique", 9,
           GREY)
    p.text(W - 50, H - 140, k["date"], "Helvetica", 10, align="right")
    p.rect(50, H - 270, W - 100, 96, stroke=k["color"], lw=1.2)
    p.text(62, H - 192, holder_label + " / Account holder", "Helvetica", 8, GREY)
    p.text(62, H - 210, v["account_holder_name"] or "", "Helvetica-Bold", 12)
    p.lines(62, H - 228, f"{vendor.address}", 440, size=9.5)
    dom = ", ".join(x for x in (k["bank"], k["branch"]) if x)
    p.text(62, H - 258, f"Domiciliation / Bank: {dom}", "Helvetica", 8.5)
    # Bank/branch routing codes only: no domestic account number, which would be an
    # unreported account_number on the page.
    parts = {"FR": [("Code banque", iban[4:9]), ("Code guichet", iban[9:14]),
                    ("Clé RIB", iban[25:27]), ("Devise", "EUR")],
             "DE": [("Bankleitzahl (BLZ)", iban[4:12]), ("Währung", "EUR")],
             "NL": [("Bankcode", iban[4:8]), ("Valuta", "EUR")]}
    cols = parts.get(vendor.country, parts["DE"])
    y = p.table(50, H - 292, [(W - 100) / len(cols)] * len(cols),
                [[a for a, _ in cols], [b for _, b in cols]], size=9.5, row_h=22,
                aligns=["center"] * len(cols))
    y = p.kv(50, y - 18, [("IBAN", iban), ("BIC", k["bic"])], 120, W - 220, size=13,
             grid=True, bold_values=True, label_font="Helvetica")
    p.lines(50, y - 24, "This document confirms the account details above for the purpose of "
            "setting up payments by direct transfer or SEPA direct debit. Please attach it "
            "to your supplier registration.", W - 100, size=8.5, color=GREY)
    p.stamp(W - 130, y - 110, 42, k["seal"], [k["city"].upper()], STAMP_BLUE)


def layout_cheque_or_rib(c, v, vendor, doc):
    k = _ctx(v, vendor, doc)
    if not k["india"]:
        p = Pen(c)
        _rib(p, v, vendor, k)
        p.footer()
        return
    s = 1.25
    pw, ph = 576 * s + 30, 264 * s + 34
    c.setPageSize((pw, ph))
    p = Pen(c, pw, ph)
    c.saveState()
    c.translate(15, 20)
    c.scale(s, s)
    _cheque(p, v, vendor, k)
    c.restoreState()
    p.footer()


def layout_bank_letter(c, v, vendor, doc):
    p, k = Pen(c), _ctx(v, vendor, doc)
    _letterhead(p, k)
    y = H - 132
    ref = f"{k['initials']}/{k['city'][:3].upper()}/{doc.issued_on.year}/{digits(k['rng'], 4)}"
    p.text(50, y, f"Ref: {ref}", "Helvetica", 10)
    p.text(W - 50, y, f"Date: {k['date']}", "Helvetica", 10, align="right")
    p.text(W / 2, y - 44, "TO WHOM IT MAY CONCERN", "Helvetica-Bold", 13, align="center")
    p.text(W / 2, y - 60, "Bank Account Confirmation", "Helvetica", 10, GREY, align="center")
    holder = v["account_holder_name"] or "the account holder"
    y = p.lines(50, y - 94, f"This is to certify that {holder} "
                f"maintains a Current Account with our {k['city']} branch. The details of the "
                "account as per our records are given below:", W - 100, size=10.5,
                leading=15)
    y = p.kv(50, y - 10, _account_rows(v, k), 170, W - 270, size=10, grid=True)
    y = p.lines(50, y - 24, "This certificate is issued at the specific request of the "
                "customer without any risk or responsibility on the part of the bank or any "
                "of its officers.", W - 100, size=10, leading=14)
    p.text(W - 50, y - 30, f"For {k['bank']}" if k["bank"] else "For the Bank",
           "Helvetica-Bold", 10, align="right")
    p.signature(W - 190, y - 76, 110, f"mgr{k['bank']}{k['city']}")
    p.stamp(W - 260, y - 80, 38, k["seal"], [k["city"].upper(), "BRANCH"])
    p.text(W - 50, y - 100, "Branch Manager", "Helvetica", 10, align="right")
    p.hline(50, W - 50, 60, lw=0.5, color=GREY)
    p.text(50, 46, f"Registered Office: 1 Commerce House, {k['city']}",
           "Helvetica", 7, GREY)
    p.footer()


def layout_statement(c, v, vendor, doc):
    p, k = Pen(c), _ctx(v, vendor, doc)
    rng = k["rng"]
    p.rect(0, H - 70, W, 70, stroke=None, fill=k["color"])
    p.logo_mark(36, H - 58, 40, Color(1, 1, 1, alpha=0.25), k["initials"])
    p.text(86, H - 38, k["bank"], "Helvetica-Bold", 16, white)
    p.text(86, H - 54, "Statement of Account", "Helvetica", 9.5, white)
    end = doc.issued_on
    start = end - timedelta(days=30)
    p.text(W - 36, H - 38, f"Period: {fmt_date(start, vendor.country)} to "
           f"{fmt_date(end, vendor.country)}", "Helvetica", 8.5, white, align="right")
    y = H - 96
    p.text(36, y, v["account_holder_name"] or "", "Helvetica-Bold", 10.5)
    p.lines(36, y - 14, f"{vendor.address}, {vendor.pincode}", 250, size=8.5)
    right = [(lbl, val) for lbl, val in _account_rows(v, k)
             if lbl not in ("Account Holder Name", "Account Opened On")]
    right.append(("Currency", "INR" if k["india"] else "EUR"))
    y2 = p.kv(310, y + 10, right, 90, W - 346 - 90, size=8.5, label_font="Helvetica")
    y = min(y - 60, y2) - 14
    bal = rng.uniform(150000, 900000)
    rows = [["Date", "Narration", "Chq/Ref No.", "Withdrawal", "Deposit", "Balance"],
            [fmt_date(start, vendor.country), "OPENING BALANCE", "", "", "",
             f"{bal:,.2f}"]]
    d = start
    narr_dr = ["NEFT DR-", "RTGS DR-", "IMPS-", "CHQ PAID-", "GST PAYMENT-", "SALARY-"]
    narr_cr = ["NEFT CR-", "RTGS CR-", "CASH DEP-", "INWARD REMIT-"]
    for _ in range(14):
        d += timedelta(days=rng.randint(1, 2))
        if d > end:
            break
        credit = rng.random() < 0.4
        amt = rng.uniform(4000, 120000)
        bal += amt if credit else -amt
        party = rng.choice(["SURYA LOGISTICS", "OM TRADERS", "VEER INDUSTRIES",
                            "GANGA FOODS", "TIRUPATI AGRO", "LAKSHMI ELECTRICALS"])
        rows.append([fmt_date(d, vendor.country),
                     (rng.choice(narr_cr if credit else narr_dr) + party)[:30],
                     digits(rng, 10), "" if credit else f"{amt:,.2f}",
                     f"{amt:,.2f}" if credit else "", f"{bal:,.2f}"])
    al = ["left", "left", "left", "right", "right", "right"]
    y = p.table(36, y, [58, 170, 76, 72, 72, W - 72 - 448], rows, size=7.5, row_h=17,
                aligns=al)
    p.text(W - 36, y - 16, f"Closing Balance: {money(bal, k['cur'])}", "Helvetica-Bold", 9,
           align="right")
    p.text(36, y - 40, "This is a computer generated statement and does not require a "
           "signature.", "Helvetica-Oblique", 8, GREY)
    p.rect(36, 40, W - 72, 26, stroke=None, fill=LIGHT)
    p.text(44, 50, "Never share your OTP, PIN or password with anyone. The bank never asks "
           "for them.", "Helvetica", 7.5, GREY)
    p.footer()


LAYOUTS = [layout_cheque_or_rib, layout_bank_letter, layout_statement]
