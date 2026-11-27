"""EU VAT registration confirmation (DE/FR/NL) - official letter, certificate, register extract."""
from datetime import timedelta

from reportlab.lib.colors import HexColor

from synth.doc_layouts.kit import (
    EU_COUNTRY,
    GREY,
    LIGHT,
    STAMP_BLUE,
    H,
    Pen,
    W,
    city_of,
    digits,
    fmt_date,
    rng_for,
)

LOCAL = {
    "DE": {
        "authority": "Finanzamt {city}",
        "title": "Mitteilung über die Erteilung der Umsatzsteuer-Identifikationsnummer",
        "en": "Notification of VAT identification number", "name": "Name / Firma",
        "address": "Anschrift", "vat": "USt-IdNr.", "country": "Mitgliedstaat", "date": "Datum",
        "valid": "Gültig ab", "taxno": "Steuernummer",
        "body": "Sehr geehrte Damen und Herren, für Ihr Unternehmen wurde die folgende "
             "Umsatzsteuer-Identifikationsnummer erteilt. Bitte geben Sie diese Nummer bei "
             "allen innergemeinschaftlichen Lieferungen und Leistungen an.",
        "close": "Mit freundlichen Grüßen", "sign": "Im Auftrag",
        "machine": "Dieses Schreiben wurde maschinell erstellt."},
    "FR": {
        "authority": "Service des Impôts des Entreprises de {city}",
        "title": "Attestation d'immatriculation à la TVA",
        "en": "Certificate of VAT registration", "name": "Dénomination",
        "address": "Adresse", "vat": "N° TVA intracommunautaire", "country": "État membre",
        "date": "Date", "valid": "Date d'effet", "taxno": "SIREN",
        "body": "Madame, Monsieur, nous vous informons que le numéro d'identification "
             "intracommunautaire suivant a été attribué à votre "
             "entreprise. Il doit figurer sur toutes vos factures.",
        "close": "Veuillez agréer nos salutations distinguées.", "sign": "Le Chef de service",
        "machine": "Document établi par traitement automatisé."},
    "NL": {
        "authority": "Belastingdienst / kantoor {city}",
        "title": "Bevestiging btw-identificatienummer", "en": "Confirmation of VAT number",
        "name": "Naam", "address": "Adres", "vat": "Btw-identificatienummer", "country": "Lidstaat",
        "date": "Datum", "valid": "Ingangsdatum", "taxno": "Omzetbelastingnummer",
        "body": "Geachte heer/mevrouw, aan uw onderneming is het onderstaande "
             "btw-identificatienummer toegekend. Vermeld dit nummer op al uw facturen.",
        "close": "Met vriendelijke groet,", "sign": "Namens de inspecteur",
        "machine": "Deze brief is automatisch aangemaakt."},
}


def _ctx(v, vendor, doc):
    L = LOCAL.get(vendor.country, LOCAL["DE"])
    rng = rng_for("vat", vendor.legal_name, doc.issued_on)
    city = city_of(vendor.address)
    return {"L": L, "rng": rng, "authority": L["authority"].format(city=city),
            "date": fmt_date(doc.issued_on, vendor.country),
            "valid": fmt_date(doc.issued_on - timedelta(days=rng.randint(3, 20)),
                              vendor.country),
            "taxno": f"{digits(rng, 2)}/{digits(rng, 3)}/{digits(rng, 5)}",
            "ref": f"{digits(rng, 4)}-{digits(rng, 6)}",
            "cname": EU_COUNTRY.get(vendor.country, vendor.country)}


def _rows(v, k, bilingual=False):
    L = k["L"]
    en = {"name": "Name", "address": "Address", "vat": "VAT number", "country": "Country",
          "valid": "Valid from"}
    def lab(key):
        if not bilingual or en[key].lower() in L[key].lower():
            return L[key]
        return f"{L[key]} / {en[key]}"

    return [(lab("name"), v["legal_name"]), (lab("address"), v["address"]),
            (lab("vat"), v["vat_number"]), (lab("country"), v["country"]),
            (lab("valid"), k["valid"])]


def layout_official_letter(c, v, vendor, doc):
    p, k = Pen(c), _ctx(v, vendor, doc)
    L = k["L"]
    p.text(56, H - 60, k["authority"], "Helvetica-Bold", 13)
    p.text(56, H - 74, f"{k['cname']}", "Helvetica", 9, GREY)
    p.text(56, H - 128, f"{k['authority']} · Postfach {digits(k['rng'], 4)}",
           "Helvetica", 6.5, GREY)
    p.hline(56, 300, H - 131, lw=0.3, color=GREY)
    y = p.lines(56, H - 146, v["legal_name"] or "", 240, size=10.5)
    parts = (v["address"] or "").split(", ")
    for i, part in enumerate(parts):
        p.text(56, y, part + ("," if i < len(parts) - 1 else ""), "Helvetica", 10.5)
        y -= 13.5
    p.kv(350, H - 140, [(L["taxno"], k["taxno"]), ("Aktenzeichen / Ref.", k["ref"]),
                        (L["date"], k["date"])], 95, 115, size=8.5, label_font="Helvetica")
    y = p.lines(56, H - 250, L["title"], W - 112, "Helvetica-Bold", 12)
    p.text(56, y - 2, L["en"], "Helvetica-Oblique", 9, GREY)
    y = p.lines(56, y - 30, L["body"], W - 112, size=10.5, leading=15)
    y = p.kv(56, y - 12, _rows(v, k), 170, W - 282, size=10.5, grid=True,
             label_font="Helvetica")
    p.text(56, y - 36, L["close"], "Helvetica", 10.5)
    p.text(56, y - 52, L["sign"], "Helvetica", 10.5)
    p.signature(60, y - 92, 100, k["authority"])
    p.text(56, y - 112, L["machine"], "Helvetica-Oblique", 8.5, GREY)
    p.footer()


def layout_certificate(c, v, vendor, doc):
    p, k = Pen(c), _ctx(v, vendor, doc)
    L = k["L"]
    navy = HexColor("#1A2E4F")
    p.rect(30, 30, W - 60, H - 60, stroke=navy, lw=2.5)
    p.rect(38, 38, W - 76, H - 76, stroke=navy, lw=0.6)
    p.text(W / 2, H - 100, k["authority"].upper(), "Times-Bold", 12, navy, align="center")
    y = H - 150
    y = p.lines(80, y, L["title"], W - 160, "Times-Bold", 17, leading=21, align="center")
    p.text(W / 2, y - 4, L["en"], "Times-Italic", 11, GREY, align="center")
    y = p.lines(70, y - 36, L["body"], W - 140, "Times-Roman", 11, leading=15)
    y = p.kv(70, y - 10, _rows(v, k, bilingual=True), 190, W - 330, size=11,
             font="Times-Roman", grid=True, label_font="Times-Roman", bold_values=True)
    y = p.kv(70, y - 20, [(f"{L['date']} / Date of issue", k["date"]),
                          (f"{L['taxno']} / Tax ref.", k["taxno"])], 190, W - 330, size=10,
             font="Times-Roman", label_font="Times-Italic")
    p.stamp(W / 2 - 40, y - 110, 52, k["authority"][:36], [k["cname"].upper()], STAMP_BLUE)
    p.signature(W - 220, y - 100, 110, k["authority"] + "cert")
    p.hline(W - 230, W - 90, y - 112, lw=0.5)
    p.text(W - 160, y - 126, L["sign"], "Times-Roman", 10, align="center")
    p.footer()


def layout_register_extract(c, v, vendor, doc):
    p, k = Pen(c), _ctx(v, vendor, doc)
    L = k["L"]
    p.rect(40, H - 96, W - 80, 56, stroke=None, fill=LIGHT)
    p.text(54, H - 62, f"{k['authority']}", "Helvetica-Bold", 12)
    p.text(54, H - 80, f"{L['en']} — register extract", "Helvetica", 9, GREY)
    p.fake_qr(W - 92, H - 92, 48, v["vat_number"] or k["ref"])
    p.text(40, H - 120, f"Extract no. {k['ref']}   |   {L['date']}: {k['date']} 10:30",
           "Courier", 9)
    p.text(40, H - 150, L["title"], "Helvetica-Bold", 11)
    y = p.kv(40, H - 160, _rows(v, k), 200, W - 280, size=9.5, font="Courier",
             label_font="Helvetica", shade=LIGHT)
    y = p.table(40, y - 24, [150, 170, W - 400], [
        ["Status", L["taxno"], "Scheme"],
        ["Active / valid", k["taxno"], "Standard VAT"]], size=9, row_h=20)
    p.lines(40, y - 26, L["machine"] + " The data shown reflects the register on the date "
            "of extraction.", W - 80, size=8.5, color=GREY)
    p.footer()


LAYOUTS = [layout_official_letter, layout_certificate, layout_register_extract]
