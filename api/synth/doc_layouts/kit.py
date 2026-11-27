"""Drawing helpers shared by the document layouts (reportlab built-in fonts only)."""
import math
import random
from datetime import date

from reportlab.lib.colors import Color, HexColor, black, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

FOOTER = "SYNTHETIC TEST DOCUMENT — NOT VALID"
GREY = HexColor("#555555")
LIGHT = HexColor("#EEEEEE")
INK_BLUE = HexColor("#1F3A93")
STAMP_BLUE = Color(0.15, 0.25, 0.65, alpha=0.75)
STAMP_RED = Color(0.70, 0.12, 0.12, alpha=0.70)
W, H = A4

# Fictional banks keyed by the IFSC bank-code prefix scenarios should use.
BANKS_BY_IFSC = {"BCBL": "Bharat Commerce Bank", "DCOB": "Deccan Co-operative Bank",
                 "SUBK": "Sahyadri Urban Bank", "KMBL": "Konkan Mercantile Bank"}
BANKS_IN = list(BANKS_BY_IFSC.values())
BANKS_EU = {"DE": "Nordhafen Handelsbank AG", "FR": "Banque Solenne",
            "NL": "Polderland Handelsbank N.V."}
EU_COUNTRY = {"DE": "Germany", "FR": "France", "NL": "Netherlands"}


def fmt_date(d: date, country: str = "IN") -> str:
    return d.strftime("%d.%m.%Y" if country == "DE" else "%d/%m/%Y")


def rng_for(*parts) -> random.Random:
    """Deterministic RNG for decorative details (reference numbers, readings...)."""
    return random.Random("|".join(str(p) for p in parts))


def digits(rng: random.Random, n: int) -> str:
    return "".join(rng.choice("0123456789") for _ in range(n))


def money(x: float, currency: str = "Rs.") -> str:
    return f"{currency} {x:,.2f}"


class Pen:
    def __init__(self, c: Canvas, page_w: float = W, page_h: float = H):
        self.c, self.w, self.h = c, page_w, page_h

    # -- text -------------------------------------------------------------------------
    def text(self, x, y, s, font="Helvetica", size=10, color=black, align="left"):
        c = self.c
        c.setFont(font, size)
        c.setFillColor(color)
        {"left": c.drawString, "right": c.drawRightString,
         "center": c.drawCentredString}[align](x, y, s)
        c.setFillColor(black)

    def lines(self, x, y, s, width, font="Helvetica", size=10, leading=None, color=black,
              align="left"):
        """Word-wrapped text in a column starting at x; returns the y below the last line."""
        leading = leading or size * 1.3
        ax = x + width / 2 if align == "center" else x
        for line in simpleSplit(s, font, size, width) or [""]:
            self.text(ax, y, line, font, size, color, align)
            y -= leading
        return y

    def kv(self, x, y, rows, label_w, value_w, size=10, font="Helvetica",
           bold_values=False, grid=False, shade=None, pad=4, label_font=None):
        """Label/value rows; rows are (label, value). Returns y below the block."""
        label_font = label_font or (font if bold_values else _bold(font))
        vfont = _bold(font) if bold_values else font
        lead = size * 1.35
        for i, (label, value) in enumerate(rows):
            value = value or ""
            lab = simpleSplit(label, label_font, size, label_w - 2 * pad) or [""]
            val = simpleSplit(value, vfont, size, value_w - 2 * pad) or [""]
            n = max(len(lab), len(val))
            row_h = n * lead + 2 * pad
            if shade and i % 2 == 0:
                self.c.setFillColor(shade)
                self.c.rect(x, y - row_h, label_w + value_w, row_h, stroke=0, fill=1)
                self.c.setFillColor(black)
            ty = y - pad - size
            for j, s in enumerate(lab):
                self.text(x + pad, ty - j * lead, s, label_font, size)
            for j, s in enumerate(val):
                self.text(x + label_w + pad, ty - j * lead, s, vfont, size)
            if grid:
                self.c.setLineWidth(0.6)
                self.c.rect(x, y - row_h, label_w, row_h)
                self.c.rect(x + label_w, y - row_h, value_w, row_h)
            y -= row_h
        return y

    def table(self, x, y, widths, rows, size=8.5, header_fill=LIGHT, font="Helvetica",
              row_h=None, aligns=None):
        """Grid table; first row is the header. Returns y below."""
        row_h = row_h or size * 2
        aligns = aligns or ["left"] * len(widths)
        self.c.setLineWidth(0.5)
        for r, row in enumerate(rows):
            if r == 0 and header_fill is not None:
                self.c.setFillColor(header_fill)
                self.c.rect(x, y - row_h, sum(widths), row_h, stroke=0, fill=1)
                self.c.setFillColor(black)
            cx = x
            for cell, cw, al in zip(row, widths, aligns):
                self.c.rect(cx, y - row_h, cw, row_h)
                f = _bold(font) if r == 0 else font
                tx = {"left": cx + 3, "right": cx + cw - 3, "center": cx + cw / 2}[al]
                self.text(tx, y - row_h / 2 - size / 3, str(cell), f, size, align=al)
                cx += cw
            y -= row_h
        return y

    # -- shapes -----------------------------------------------------------------------
    def rect(self, x, y, w, h, stroke=black, fill=None, lw=0.8, radius=0):
        c = self.c
        c.setLineWidth(lw)
        c.setStrokeColor(stroke or black)
        if fill is not None:
            c.setFillColor(fill)
        args = {"stroke": 1 if stroke is not None else 0, "fill": 1 if fill is not None else 0}
        if radius:
            c.roundRect(x, y, w, h, radius, **args)
        else:
            c.rect(x, y, w, h, **args)
        c.setFillColor(black)
        c.setStrokeColor(black)

    def hline(self, x1, x2, y, lw=0.6, color=black, dash=None):
        c = self.c
        c.setLineWidth(lw)
        c.setStrokeColor(color)
        if dash:
            c.setDash(*dash)
        c.line(x1, y, x2, y)
        c.setDash()
        c.setStrokeColor(black)

    def signature(self, x, y, width, seed, color=INK_BLUE):
        """A loopy hand-drawn-looking scrawl starting at (x, y)."""
        rng = rng_for("sig", seed)
        c = self.c
        c.setStrokeColor(color)
        c.setLineWidth(1.1)
        p = c.beginPath()
        p.moveTo(x, y)
        cx, cy = x, y
        steps = 6
        for i in range(steps):
            nx = x + width * (i + 1) / steps
            ny = y + rng.uniform(-6, 10)
            p.curveTo(cx + rng.uniform(5, 18), cy + rng.uniform(8, 22),
                      nx - rng.uniform(5, 18), ny - rng.uniform(8, 20), nx, ny)
            cx, cy = nx, ny
        c.drawPath(p, stroke=1, fill=0)
        c.line(x + width * 0.1, y - 6, x + width * 0.85, y - 3)
        c.setStrokeColor(black)

    def stamp(self, cx, cy, r, ring_text, center_lines, color=STAMP_BLUE):
        """Round rubber stamp with text around the ring."""
        c = self.c
        c.saveState()
        c.setStrokeColor(color)
        c.setFillColor(color)
        c.setLineWidth(1.6)
        c.circle(cx, cy, r)
        c.setLineWidth(0.8)
        c.circle(cx, cy, r * 0.72)
        size = r * 0.16
        c.setFont("Helvetica-Bold", size)
        ring = ring_text.upper() + "  *  "
        step = 360 / max(len(ring), 1)
        for i, ch in enumerate(ring):
            ang = 90 - i * step
            c.saveState()
            c.translate(cx + r * 0.86 * math.cos(math.radians(ang)),
                        cy + r * 0.86 * math.sin(math.radians(ang)))
            c.rotate(ang - 90)
            c.drawCentredString(0, -size / 3, ch)
            c.restoreState()
        n = len(center_lines)
        for i, s in enumerate(center_lines):
            c.setFont("Helvetica-Bold", size * 0.95)
            c.drawCentredString(cx, cy + (n / 2 - i - 0.75) * size * 1.25, s)
        c.restoreState()

    def box_stamp(self, x, y, lines, color=STAMP_RED, size=9, angle=0):
        c = self.c
        c.saveState()
        c.translate(x, y)
        c.rotate(angle)
        wmax = max(c.stringWidth(s, "Helvetica-Bold", size) for s in lines) + 12
        h = len(lines) * size * 1.35 + 8
        c.setStrokeColor(color)
        c.setFillColor(color)
        c.setLineWidth(1.5)
        c.rect(0, 0, wmax, h)
        for i, s in enumerate(lines):
            c.setFont("Helvetica-Bold", size)
            c.drawCentredString(wmax / 2, h - 4 - (i + 1) * size * 1.3 + 2, s)
        c.restoreState()

    def fake_qr(self, x, y, size, seed, n=25):
        rng = rng_for("qr", seed)
        m = size / n
        c = self.c
        c.setFillColor(black)
        for i in range(n):
            for j in range(n):
                if _in_finder(i, j, n):
                    continue
                if rng.random() < 0.48:
                    c.rect(x + i * m, y + j * m, m, m, stroke=0, fill=1)
        for fx, fy in ((0, 0), (n - 7, 0), (0, n - 7)):
            c.rect(x + fx * m, y + fy * m, 7 * m, 7 * m, stroke=0, fill=1)
            c.setFillColor(white)
            c.rect(x + (fx + 1) * m, y + (fy + 1) * m, 5 * m, 5 * m, stroke=0, fill=1)
            c.setFillColor(black)
            c.rect(x + (fx + 2) * m, y + (fy + 2) * m, 3 * m, 3 * m, stroke=0, fill=1)

    def logo_mark(self, x, y, s, color, letters):
        """Generic monogram badge (not any real organisation's logo)."""
        self.rect(x, y, s, s, stroke=None, fill=color, radius=s * 0.18)
        self.text(x + s / 2, y + s * 0.32, letters, "Helvetica-Bold", s * 0.42, white,
                  align="center")

    def footer(self):
        self.text(self.w / 2, 10, FOOTER, "Helvetica", 5.5, HexColor("#9A9A9A"),
                  align="center")


def _bold(font: str) -> str:
    return {"Helvetica": "Helvetica-Bold", "Times-Roman": "Times-Bold",
            "Courier": "Courier-Bold"}.get(font, font)


def _in_finder(i, j, n) -> bool:
    return any(fx <= i < fx + 8 and fy <= j < fy + 8
               for fx, fy in ((0, 0), (n - 8, 0), (0, n - 8)))


def bank_name_for(vendor) -> str:
    if vendor.country == "IN":
        key = (vendor.ifsc or vendor.legal_name)[:4]
        return BANKS_BY_IFSC.get(key) or BANKS_IN[sum(map(ord, key)) % len(BANKS_IN)]
    return BANKS_EU.get(vendor.country, "Nordhafen Handelsbank AG")


def city_of(address: str) -> str:
    parts = [p.strip() for p in address.split(",") if p.strip()]
    if len(parts) >= 2 and not any(ch.isdigit() for ch in parts[-2]):
        return parts[-2]
    return parts[-1].split()[-1] if parts else ""


def state_of(address: str) -> str:
    parts = [p.strip() for p in address.split(",") if p.strip()]
    return parts[-1] if parts else ""


def constitution(legal_name: str) -> str:
    n = legal_name.lower()
    if "private limited" in n or "pvt ltd" in n or "pvt. ltd" in n:
        return "Private Limited Company"
    if "limited" in n or n.endswith(" ltd"):
        return "Public Limited Company"
    if "llp" in n:
        return "Limited Liability Partnership"
    if "& sons" in n or n.endswith(" co") or "& co" in n:
        return "Partnership"
    return "Proprietorship"
