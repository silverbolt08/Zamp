"""Address proof - electricity bill, leave & license agreement, broadband bill."""
from datetime import timedelta

from reportlab.lib.colors import HexColor, white

from synth.doc_layouts.kit import (
    GREY,
    LIGHT,
    H,
    Pen,
    W,
    city_of,
    digits,
    fmt_date,
    money,
    rng_for,
)

POWER_IN = ["Western Grid Power Distribution Co. Ltd.",
            "Southern Urban Electricity Supply Co. Ltd.",
            "Eastern Plains Power Distribution Ltd."]
POWER_EU = {"DE": "Nordsee Energieversorgung GmbH", "FR": "Lumière Distribution SAS",
            "NL": "Deltastroom Energie B.V."}
LANDLORDS = ["Suresh Narayan Kulkarni", "Meena Raghavan", "Harish Chandra Gupta",
             "Farida Sheikh", "Joseph D'Souza"]


def _ctx(v, vendor, doc):
    rng = rng_for("addr", vendor.legal_name, doc.issued_on, doc.layout)
    india = vendor.country == "IN"
    return {"rng": rng, "india": india, "city": city_of(vendor.address),
            "cur": "Rs." if india else "EUR",
            "due": fmt_date(doc.issued_on + timedelta(days=15), vendor.country),
            "from": fmt_date(doc.issued_on - timedelta(days=31), vendor.country),
            "to": fmt_date(doc.issued_on - timedelta(days=1), vendor.country),
            "consumer": digits(rng, 12)}


def layout_electricity_bill(c, v, vendor, doc):
    p, k = Pen(c), _ctx(v, vendor, doc)
    rng = k["rng"]
    utility = POWER_IN[sum(map(ord, k["city"])) % len(POWER_IN)] if k["india"] \
        else POWER_EU.get(vendor.country, POWER_EU["DE"])
    green = HexColor("#1B5E20")
    p.logo_mark(40, H - 88, 46, green, "".join(w[0] for w in utility.split()[:2]))
    p.text(96, H - 58, utility, "Helvetica-Bold", 15, green)
    p.text(96, H - 74, f"Power House Road, {k['city']}  |  Helpline 1912", "Helvetica", 8.5,
           GREY)
    p.text(96, H - 86, "ELECTRICITY BILL CUM TAX INVOICE", "Helvetica-Bold", 9)
    y = p.kv(W - 40 - 235, H - 100, [("Bill Date", v["document_date"]),
                           ("Bill No.", digits(rng, 10)),
                           ("Billing Period", f"{k['from']} - {k['to']}"),
                           ("Due Date", k["due"])], 80, 155, size=8.5, grid=True,
             label_font="Helvetica")
    p.rect(40, y - 128, W - 80, 118, stroke=green, lw=1)
    p.text(52, y - 26, "Consumer Name", "Helvetica", 8, GREY)
    p.text(52, y - 40, v["name"] or "", "Helvetica-Bold", 11)
    p.text(52, y - 58, "Supply Address", "Helvetica", 8, GREY)
    yy = p.lines(52, y - 71, v["address"] or "", 300, size=9.5)
    p.text(52, yy - 2, f"PIN: {v['pincode'] or ''}", "Helvetica-Bold", 9.5)
    p.kv(370, y - 16, [("Consumer No.", k["consumer"]), ("Tariff", "LT-5 Industrial"),
                       ("Sanctioned Load", f"{rng.choice([15, 20, 25, 40])} kW"),
                       ("Meter No.", f"M{digits(rng, 8)}"), ("Phase", "Three")],
         80, 105, size=8.5, label_font="Helvetica")
    y -= 150
    prev = rng.randint(20000, 90000)
    units = rng.randint(1200, 6500)
    y = p.table(40, y, [120, 95, 95, 95, W - 80 - 405], [
        ["Meter Reading", "Previous", "Present", "Multiplying Factor", "Units Consumed"],
        ["kWh", str(prev), str(prev + units), "1", str(units)]], size=8.5, row_h=18)
    energy = units * 7.35
    fixed = 1450.0
    fac = units * 0.32
    duty = (energy + fixed) * 0.06
    total = energy + fixed + fac + duty
    rows = [["Particulars", f"Amount ({k['cur']})"],
            ["Energy Charges", f"{energy:,.2f}"], ["Fixed / Demand Charges", f"{fixed:,.2f}"],
            ["Fuel Cost Adjustment", f"{fac:,.2f}"], ["Electricity Duty @ 6%", f"{duty:,.2f}"],
            ["Total Current Bill", f"{total:,.2f}"]]
    y = p.table(40, y - 18, [300, W - 380], rows, size=9, row_h=19,
                aligns=["left", "right"])
    p.rect(40, y - 56, W - 80, 40, stroke=None, fill=HexColor("#E8F5E9"))
    p.text(52, y - 41, "AMOUNT PAYABLE BY DUE DATE", "Helvetica-Bold", 11, green)
    p.text(W - 52, y - 41, money(round(total), k["cur"]), "Helvetica-Bold", 14, green,
           align="right")
    p.text(40, y - 74, "Pay online or at any collection centre. A late payment surcharge of "
           "1.25% per month applies after the due date.", "Helvetica", 7.5, GREY)
    p.hline(30, W - 30, 130, dash=(4, 3), color=GREY)
    p.text(40, 112, "PAYMENT SLIP - please return this portion with your payment",
           "Helvetica-Bold", 8)
    p.kv(40, 104, [("Consumer No.", k["consumer"]), ("Due Date", k["due"]),
                   ("Amount", money(round(total), k["cur"]))], 90, 160, size=8.5,
         label_font="Helvetica")
    p.text(W - 60, 60, "Received with thanks", "Helvetica-Oblique", 8, GREY, align="right")
    p.footer()


def layout_rent_agreement(c, v, vendor, doc):
    p, k = Pen(c), _ctx(v, vendor, doc)
    rng = k["rng"]
    landlord = rng.choice(LANDLORDS)
    rent = rng.choice([45000, 60000, 85000, 120000, 150000])
    full = ", ".join(x for x in (v["address"], v["pincode"]) if x)
    tw, x = W - 130, 65
    p.text(W / 2, H - 70, "LEAVE AND LICENSE AGREEMENT", "Times-Bold", 16, align="center")
    p.hline(W / 2 - 150, W / 2 + 150, H - 76, lw=0.8)
    paras = [
        (f"This Leave and License Agreement is made and executed at {k['city']} on "
        f"{v['document_date'] or ''},"),
        (f"BETWEEN {landlord}, an adult Indian inhabitant, hereinafter referred to as the "
        "\"LICENSOR\" (which expression shall include his/her heirs, executors and assigns) "
        "of the ONE PART;"),
        (f"AND {v['name'] or ''}, having its office at the premises described below, "
        "acting through its authorised signatory, hereinafter referred to as the "
        "\"LICENSEE\" of the OTHER PART."),
        ("WHEREAS the Licensor is the absolute owner of the premises described in the "
        "Schedule hereunder and has agreed to grant the Licensee a licence to use the same "
        "on the following terms and conditions:"),
        ("1. PERIOD: The licence is granted for a period of eleven (11) months commencing "
        "from the date of this agreement, renewable by mutual consent."),
        (f"2. COMPENSATION: The Licensee shall pay a monthly licence fee of Rs. {rent:,}/- "
        "on or before the 5th day of each English calendar month."),
        (f"3. DEPOSIT: The Licensee has paid an interest-free refundable security deposit of "
        f"Rs. {rent * 3:,}/- which shall be refunded on vacating the premises."),
        ("4. USE: The premises shall be used only for the lawful business purposes of the "
        "Licensee, and the Licensee shall not sub-let or part with possession."),
        ("5. CHARGES: Electricity and water charges as per actual consumption shall be "
        "borne by the Licensee; municipal taxes shall be borne by the Licensor."),
    ]
    y = H - 108
    for para in paras:
        y = p.lines(x, y, para, tw, "Times-Roman", 11, leading=15) - 7
    p.text(x, y - 8, "SCHEDULE OF THE PREMISES", "Times-Bold", 11)
    p.rect(x, y - 58, tw, 40, lw=0.8)
    p.lines(x + 8, y - 34, full, tw - 16, "Times-Bold", 11)
    y -= 92
    p.text(x, y, "IN WITNESS WHEREOF the parties have signed this agreement on the day and "
           "year first above written.", "Times-Italic", 10)
    y -= 70
    p.signature(x + 10, y + 22, 100, landlord)
    p.text(x, y, landlord, "Times-Roman", 10)
    p.text(x, y - 13, "LICENSOR", "Times-Bold", 10)
    p.signature(W - 230, y + 22, 100, vendor.signatory_name)
    p.text(W - 240, y, f"For {v['name'] or ''}", "Times-Roman", 10)
    p.text(W - 240, y - 13, "LICENSEE (Authorised Signatory)", "Times-Bold", 10)
    p.text(x, y - 50, "WITNESSES:", "Times-Bold", 10)
    p.text(x, y - 66, "1. ______________________", "Times-Roman", 10)
    p.text(W / 2, y - 66, "2. ______________________", "Times-Roman", 10)
    p.footer()


def layout_broadband_bill(c, v, vendor, doc):
    p, k = Pen(c), _ctx(v, vendor, doc)
    rng = k["rng"]
    purple = HexColor("#4A148C")
    side = 170
    p.rect(0, 0, side, H, stroke=None, fill=purple)
    p.logo_mark(24, H - 84, 50, HexColor("#7C43BD"), "SF")
    p.text(24, H - 104, "Skyline Fibernet", "Helvetica-Bold", 13, white)
    p.text(24, H - 118, "& Telecom Pvt. Ltd.", "Helvetica", 9, white)
    plan = rng.choice([("Business Fibre 300 Mbps", 2499), ("Business Fibre 500 Mbps", 3999),
                       ("Business Fibre 1 Gbps", 5999)])
    tax = plan[1] * 0.18
    total = plan[1] + tax
    yy = H - 180
    for label, val in (("Amount Due", money(total, k["cur"])), ("Due Date", k["due"]),
                       ("Account No.", k["consumer"][:10]),
                       ("Relationship No.", digits(rng, 9))):
        p.text(24, yy, label, "Helvetica", 8.5, HexColor("#D1C4E9"))
        p.text(24, yy - 16, val, "Helvetica-Bold", 12, white)
        yy -= 52
    p.text(24, 60, "Pay via UPI, net banking", "Helvetica", 7.5, HexColor("#D1C4E9"))
    p.text(24, 48, "or auto-debit", "Helvetica", 7.5, HexColor("#D1C4E9"))
    x = side + 28
    tw = W - x - 36
    p.text(x, H - 60, "Broadband Bill / Tax Invoice", "Helvetica-Bold", 16, purple)
    p.text(x, H - 80, f"Bill Date: {v['document_date'] or ''}", "Helvetica-Bold", 10)
    p.text(x + tw, H - 80, f"Invoice No. SFT/{doc.issued_on:%y%m}/{digits(rng, 6)}",
           "Helvetica", 9, align="right")
    p.hline(x, x + tw, H - 92, lw=0.6, color=GREY)
    p.text(x, H - 114, "BILL TO", "Helvetica", 8, GREY)
    y = p.lines(x, H - 130, v["name"] or "", tw, "Helvetica-Bold", 11)
    y = p.lines(x, y, v["address"] or "", tw * 0.8, size=9.5)
    p.text(x, y, f"PIN Code: {v['pincode'] or ''}", "Helvetica", 9.5)
    p.text(x, y - 16, f"Installation address same as billing address  |  Ph: {vendor.phone}",
           "Helvetica", 8, GREY)
    y -= 46
    p.text(x, y, "Plan Details", "Helvetica-Bold", 11, purple)
    y = p.table(x, y - 8, [tw * 0.4, tw * 0.38, tw * 0.22], [
        ["Plan", "Billing Period", "Rental"],
        [plan[0], f"{k['from']} - {k['to']}", f"{plan[1]:,.2f}"]], size=8.5, row_h=20,
        header_fill=HexColor("#EDE7F6"), aligns=["left", "left", "right"])
    used = rng.randint(800, 4800)
    y -= 26
    p.text(x, y, "Usage Summary", "Helvetica-Bold", 11, purple)
    y = p.table(x, y - 8, [tw * 0.5, tw * 0.5], [
        ["Data Used", "Static IP"], [f"{used} GB of Unlimited", "1 x IPv4 included"]],
        size=8.5, row_h=20, header_fill=HexColor("#EDE7F6"))
    y -= 26
    p.text(x, y, "Charges", "Helvetica-Bold", 11, purple)
    y = p.table(x, y - 8, [tw * 0.65, tw * 0.35], [
        ["Description", f"Amount ({k['cur']})"], ["Monthly rental", f"{plan[1]:,.2f}"],
        ["CGST @ 9%", f"{tax / 2:,.2f}"], ["SGST @ 9%", f"{tax / 2:,.2f}"],
        ["Total Amount Payable", f"{total:,.2f}"]], size=9, row_h=20,
        header_fill=LIGHT, aligns=["left", "right"])
    p.lines(x, y - 24, "This is a computer generated invoice and does not require a "
            "signature. For queries write to care@skylinefibernet.example.", tw, size=8,
            color=GREY)
    p.footer()


LAYOUTS = [layout_electricity_bill, layout_rent_agreement, layout_broadband_bill]
