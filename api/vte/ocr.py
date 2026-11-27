"""Tesseract OCR cross-check helpers (see Task 11 for how results are used)."""
from __future__ import annotations

import io
import logging
import os
import re
import shutil

from PIL import Image, ImageOps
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


def _pages(content: bytes, mime: str) -> list[Image.Image]:
    if mime == "application/pdf":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(content)
        try:
            return [pdf[i].render(scale=200 / 72).to_pil() for i in range(len(pdf))]
        finally:
            pdf.close()
    return [Image.open(io.BytesIO(content))]


def _prepare(img: Image.Image, pt) -> Image.Image:
    img = ImageOps.exif_transpose(img) or img
    img = img.convert("RGB")
    try:
        osd = pt.image_to_osd(img)
        m = re.search(r"Rotate:\s*(\d+)", osd)
        angle = int(m.group(1)) if m else 0
        if angle:
            img = img.rotate(-angle, expand=True, fillcolor=(255, 255, 255))
    except Exception:  # OSD fails on low-text images; proceed unrotated
        pass
    return ImageOps.autocontrast(ImageOps.grayscale(img))


def ocr_text(content: bytes, mime: str) -> str:
    """OCR a PDF or image; returns "" if Tesseract is unavailable or fails."""
    try:
        pt = _tesseract()
        if pt is None:
            return ""
        out = [pt.image_to_string(_prepare(p, pt)) for p in _pages(content, mime)]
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
