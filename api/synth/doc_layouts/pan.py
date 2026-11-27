"""PAN card - card-only scan (new style), attested A4 photocopy, older-style card."""
from datetime import date

from reportlab.lib.colors import HexColor

from synth.doc_layouts.kit import GREY, STAMP_BLUE, H, Pen, W, city_of, fmt_date, rng_for

CARD_W, CARD_H = 243, 153  # points, ISO ID-1 card at 1:1


def _incorporated(vendor, doc) -> str:
    rng = rng_for("pan", vendor.legal_name)
    year = doc.issued_on.year - rng.randint(0, 6)
    return fmt_date(date(year, rng.randint(1, 12), rng.randint(1, 28)))


def _clip_card(c, radius):
    path = c.beginPath()
    path.roundRect(0, 0, CARD_W, CARD_H, radius)
    c.clipPath(path, stroke=0, fill=0)


def _card_border(p, x, y, s, color, radius):
    p.rect(x, y, CARD_W * s, CARD_H * s, stroke=color, lw=1.2, radius=radius * s)


def _hologram(c, cx, cy, r):
    for i, col in enumerate(("#C3D3E0", "#D6C9E3", "#C9E3D6", "#E3DCC9")):
        c.setStrokeColor(HexColor(col))
        c.setLineWidth(1.4)
        c.circle(cx, cy, r - i * 3, stroke=1, fill=0)


def _new_card(p, x, y, s, v, vendor, doc):
    c = p.c
    c.saveState()
    c.translate(x, y)
    c.scale(s, s)
    _clip_card(c, 8)
    p.rect(0, 0, CARD_W, CARD_H, stroke=None, fill=HexColor("#E4EEF5"))
    p.rect(0, 122, CARD_W, 31, stroke=None, fill=HexColor("#C9DCEA"))
    p.text(12, 136, "INCOME TAX DEPARTMENT", "Helvetica-Bold", 8.5)
    p.text(CARD_W - 12, 136, "GOVT. OF INDIA", "Helvetica-Bold", 8.5, align="right")
    p.text(12, 110, "Permanent Account Number Card", "Helvetica", 6)
    p.text(12, 95, v["pan"] or "", "Helvetica-Bold", 12)
    p.text(12, 80, "Name", "Helvetica", 5.5, GREY)
    p.lines(12, 71, v["name"] or "", 150, "Helvetica-Bold", 7.5, leading=9)
    p.text(12, 42, "Date of Incorporation/Formation", "Helvetica", 5.5, GREY)
    p.text(12, 33, _incorporated(vendor, doc), "Helvetica-Bold", 7.5)
    p.fake_qr(178, 20, 52, v["pan"])
    _hologram(c, 205, 100, 13)
    c.restoreState()
    _card_border(p, x, y, s, HexColor("#9DB3C4"), 8)


def _old_card(p, x, y, s, v, vendor, doc):
    c = p.c
    c.saveState()
    c.translate(x, y)
    c.scale(s, s)
    _clip_card(c, 7)
    p.rect(0, 0, CARD_W, CARD_H, stroke=None, fill=HexColor("#D9E5EE"))
    c.setStrokeColor(HexColor("#CBDAE6"))
    c.setLineWidth(0.4)
    for i in range(-150, 250, 9):
        c.line(i, 0, i + 153, CARD_H)
    p.rect(0, 126, CARD_W, 27, stroke=None, fill=HexColor("#E9F0F5"))
    p.text(10, 135, "INCOME TAX DEPARTMENT", "Helvetica-Bold", 8)
    p.text(CARD_W - 10, 135, "GOVT. OF INDIA", "Helvetica-Bold", 8, align="right")
    yy = p.lines(14, 108, v["name"] or "", 200, "Helvetica-Bold", 8, leading=10)
    p.text(14, yy - 6, _incorporated(vendor, doc), "Helvetica-Bold", 8)
    p.text(14, 52, "Permanent Account Number", "Helvetica", 6.5)
    p.text(14, 36, v["pan"] or "", "Helvetica-Bold", 12.5)
    _hologram(c, 209, 30, 14)
    c.restoreState()
    _card_border(p, x, y, s, HexColor("#8FA6B8"), 7)


def layout_card_scan(c, v, vendor, doc):
    s = 2.4
    pw, ph = CARD_W * s + 40, CARD_H * s + 40
    c.setPageSize((pw, ph))
    p = Pen(c, pw, ph)
    _new_card(p, 20, 22, s, v, vendor, doc)
    p.footer()


def layout_attested_photocopy(c, v, vendor, doc):
    p = Pen(c)
    s = 1.75
    p.text(60, H - 60, "Copy of PAN Card", "Helvetica-Bold", 11, GREY)
    _new_card(p, 60, H - 90 - CARD_H * s, s, v, vendor, doc)
    y = H - 120 - CARD_H * s
    p.text(80, y - 40, "Self Attested", "Times-BoldItalic", 20, STAMP_BLUE)
    p.signature(80, y - 80, 120, vendor.signatory_name)
    if v["name"]:  # the printed (truth) name, so an overridden name is not contradicted
        p.text(80, y - 104, f"For {v['name']}", "Helvetica-Bold", 10)
    p.text(80, y - 118, f"{vendor.signatory_name}, Authorised Signatory", "Helvetica", 10)
    p.stamp(W - 150, y - 85, 46, (v["name"] or "Authorised Signatory")[:34],
            [city_of(vendor.address).upper()])
    p.footer()


def layout_old_card(c, v, vendor, doc):
    s = 2.4
    pw, ph = CARD_W * s + 40, CARD_H * s + 40
    c.setPageSize((pw, ph))
    p = Pen(c, pw, ph)
    _old_card(p, 20, 22, s, v, vendor, doc)
    p.footer()


LAYOUTS = [layout_card_scan, layout_attested_photocopy, layout_old_card]
