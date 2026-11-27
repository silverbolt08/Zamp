"""Tesseract OCR cross-check helpers (see Task 11 for how results are used)."""
from __future__ import annotations

import io
import logging
import os
import re
import shutil

from PIL import Image, ImageFilter, ImageOps
from rapidfuzz import fuzz

log = logging.getLogger(__name__)

_WIN_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
_tess_state: dict = {"checked": False, "ok": False}

_CONFUSABLES = str.maketrans({"O": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6"})


def _tesseract():
    """Lazily locate the binary; returns pytesseract or None."""
    if not _tess_state["checked"]:
        _tess_state["checked"] = True
        import pytesseract

        found = shutil.which("tesseract")
        if not found and os.path.exists(_WIN_TESSERACT):
            found = _WIN_TESSERACT
        if found:
            pytesseract.pytesseract.tesseract_cmd = found
            _tess_state["ok"] = True
        else:
            log.warning("tesseract binary not found; OCR cross-check disabled")
    if not _tess_state["ok"]:
        return None
    import pytesseract

    return pytesseract


# Each page is read twice and the texts concatenated, so either reading can confirm a value.
# Tesseract's LSTM misreads the odd character on clean renders (6 -> E, 0 -> O0, 2 -> Z2), and
# which characters it misreads depends on pixel scale, sharpening and page segmentation, so
# two readings that differ in all three rarely fail on the same value. The pair was chosen on
# the generated corpus under both Tesseract 5.4 (Windows) and 5.5 (Debian image); standard
# flags only. Each reading: (PDF render dpi, filter, tesseract config). Images are read at
# their own resolution.
_READINGS = (
    (150, None, ""),  # full-page layout analysis, as Tesseract defaults
    (200, ImageFilter.UnsharpMask(radius=2, percent=150, threshold=3), "--oem 1 --psm 11"),
)


def _pages(content: bytes, mime: str) -> list[dict[int, Image.Image]]:
    """Each page as {dpi: image} for every dpi the readings use."""
    dpis = sorted({dpi for dpi, _, _ in _READINGS})
    if mime == "application/pdf":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(content)
        try:
            return [{d: pdf[i].render(scale=d / 72).to_pil() for d in dpis}
                    for i in range(len(pdf))]
        finally:
            pdf.close()
    img = Image.open(io.BytesIO(content))
    img = ImageOps.exif_transpose(img) or img
    return [dict.fromkeys(dpis, img)]


def _rotation(img: Image.Image, pt) -> int:
    """Clockwise degrees the page is turned, from Tesseract OSD; 0 if OSD can't tell."""
    try:
        m = re.search(r"Rotate:\s*(\d+)", pt.image_to_osd(img.convert("RGB")))
        return int(m.group(1)) if m else 0
    except Exception:  # noqa: BLE001 - OSD fails on low-text images; proceed unrotated
        return 0


def _prepare(img: Image.Image, angle: int) -> Image.Image:
    img = img.convert("RGB")
    if angle:
        img = img.rotate(-angle, expand=True, fillcolor=(255, 255, 255))
    return ImageOps.autocontrast(ImageOps.grayscale(img))


def ocr_text(content: bytes, mime: str) -> str:
    """OCR a PDF or image; returns "" if Tesseract is unavailable or fails."""
    try:
        pt = _tesseract()
        if pt is None:
            return ""
        out = []
        for renders in _pages(content, mime):
            angle = _rotation(renders[max(renders)], pt)  # once per page, at the best render
            for dpi, filt, config in _READINGS:
                img = _prepare(renders[dpi], angle)
                out.append(pt.image_to_string(img.filter(filt) if filt else img, config=config))
    except Exception:
        log.exception("OCR failed")
        return ""
    return "\n".join(out)


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper()).translate(_CONFUSABLES)


def _tokens(text: str) -> list[str]:
    return [t for t in (_norm(x) for x in re.split(r"[^A-Za-z0-9]+", text or "")) if t]


def value_in_text(value: str, text: str) -> bool:
    """Exact match on token boundaries (1-4 consecutive tokens joined), after
    normalisation + OCR-confusable mapping. Fuzzy matching is allowed only for
    multi-word values (names, addresses) of >= 8 normalised chars."""
    if not value:
        return False
    raw = str(value).strip()
    v = _norm(raw)
    if not v:
        return False
    toks = _tokens(text)
    for i in range(len(toks)):
        acc = ""
        for j in range(i, min(i + 4, len(toks))):
            acc += toks[j]
            if acc == v:
                return True
            if len(acc) >= len(v):
                break
    if re.search(r"\s", raw) and len(v) >= 8:
        return fuzz.partial_ratio(v, _norm(text or "")) >= 90
    return False
