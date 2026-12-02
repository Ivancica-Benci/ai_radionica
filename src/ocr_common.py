"""Zajedničko za sve module: učitavanje slike, predobrada i OCR s položajima riječi.

Dva OCR "motora" (isti izlaz):
  - EasyOCR (preporučeno, pip install easyocr)
  - Tesseract (rezerva; treba instaliran program tesseract)
Odabir: automatski, ili postavi okolinsku varijablu OCR_BACKEND=easyocr|tesseract.
"""
import csv
import io
import os
import subprocess
import tempfile

from PIL import Image, ImageOps

_reader = None


def ucitaj_sliku(putanja_ili_slika) -> Image.Image:
    if isinstance(putanja_ili_slika, Image.Image):
        return putanja_ili_slika.convert("RGB")
    return ImageOps.exif_transpose(Image.open(putanja_ili_slika)).convert("RGB")


def varijanta_slike(slika: Image.Image, naziv: str) -> Image.Image:
    """orig | kontrast | inv (invertirano) | x2 (uvećano 2x s kontrastom)"""
    if naziv == "orig":
        return slika
    sivo = ImageOps.autocontrast(ImageOps.grayscale(slika), cutoff=2)
    if naziv == "kontrast":
        return sivo
    if naziv == "inv":
        return ImageOps.invert(sivo)
    if naziv == "x2":
        return sivo.resize((sivo.width * 2, sivo.height * 2), Image.LANCZOS)
    raise ValueError(naziv)


def _backend() -> str:
    pref = os.getenv("OCR_BACKEND", "auto")
    if pref in ("easyocr", "tesseract"):
        return pref
    try:
        import easyocr  # noqa: F401
        return "easyocr"
    except ImportError:
        return "tesseract"


def _token(text, conf, x1, y1, x2, y2):
    return {"text": text, "conf": float(conf), "x1": x1, "x2": x2, "y1": y1, "y2": y2,
            "cy": (y1 + y2) / 2, "h": max(y2 - y1, 1)}


def _tokeni_easyocr(slika, znakovi=None):
    global _reader
    import numpy as np
    if _reader is None:
        import easyocr
        _reader = easyocr.Reader(["en"], gpu=False)  # prvi put skida modele (treba internet)
    tokeni = []
    for bbox, tekst, conf in _reader.readtext(np.array(slika.convert("RGB")), **({"allowlist": znakovi} if znakovi else {})):
        xs, ys = [p[0] for p in bbox], [p[1] for p in bbox]
        tokeni.append(_token(tekst, conf, min(xs), min(ys), max(xs), max(ys)))
    return tokeni


def _tokeni_tesseract(slika, psm=11, znakovi=None):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x.png")
        slika.save(p)
        cmd = ["tesseract", p, "stdout", "--psm", str(psm)]
        if znakovi:
            cmd += ["-c", f"tessedit_char_whitelist={znakovi}"]
        izlaz = subprocess.run(cmd + ["tsv"], capture_output=True, text=True).stdout
    tokeni = []
    for r in csv.DictReader(io.StringIO(izlaz), delimiter="\t", quoting=csv.QUOTE_NONE):
        tekst = (r.get("text") or "").strip()
        try:
            conf = float(r["conf"])
            x, y, w, h = (int(r[k]) for k in ("left", "top", "width", "height"))
        except (KeyError, TypeError, ValueError):
            continue
        if tekst and conf >= 0:
            tokeni.append(_token(tekst, conf / 100, x, y, x + w, y + h))
    return tokeni


def ocr_tokeni(slika, rotacija: int = 0, varijanta: str = "orig", psm: int = 11, znakovi: str | None = None):
    """Vraća (tokeni, širina_slike). Token = riječ/tekst + okvir.
    rotacija: 0/90/180/270 (stupnjeva, okreće sliku prije čitanja)."""
    s = ucitaj_sliku(slika)
    if rotacija:
        s = s.rotate(rotacija, expand=True)
    s = varijanta_slike(s, varijanta)
    tokeni = _tokeni_easyocr(s, znakovi) if _backend() == "easyocr" else _tokeni_tesseract(s, psm, znakovi)
    return tokeni, s.width
