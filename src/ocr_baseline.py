"""Pristup A: OCR cijele slike + pravila (regex, popis ključnih riječi).
Namjerno jednostavan: ne zna "što je što" pa može pronaći samo ono što ima
prepoznatljiv oblik (VIN, datum, gorivo, poznate marke)."""
import re

from ocr_common import ocr_tokeni
from vin_check import VIN_RE, ocisti_vin

MARKE = ["VOLKSWAGEN", "AUDI", "BMW", "MERCEDES", "OPEL", "FORD", "RENAULT", "PEUGEOT",
         "CITROEN", "FIAT", "TOYOTA", "SKODA", "SEAT", "HYUNDAI", "KIA", "MAZDA",
         "NISSAN", "HONDA", "VOLVO", "SUZUKI", "DACIA", "ALFA ROMEO", "TESLA"]
GORIVA = ["DIESEL", "BENZIN", "ELEKTRO", "HIBRID", "LPG", "PLIN"]


def ekstrahiraj(putanja_slike: str) -> dict:
    tokeni, _ = ocr_tokeni(putanja_slike)
    tekst = " ".join(t["text"] for t in tokeni).upper()

    vin = ""
    for t in tokeni:
        s = ocisti_vin(t["text"])
        if len(s) == 17 and VIN_RE.match(s):
            vin = s
            break

    datum = re.search(r"\d{2}\.\d{2}\.\d{4}", tekst)
    marka = next((m for m in MARKE if m in tekst), "")
    gorivo = next((g.capitalize() for g in GORIVA if g in tekst), "")

    return {"vin": vin, "marka": marka, "model": "", "tip_model": "", "gorivo": gorivo,
            "snaga_kw": "", "obujam_cm3": "", "datum_b": datum.group(0) if datum else ""}
