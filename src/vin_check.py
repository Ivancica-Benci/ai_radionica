"""Pomoćne funkcije za VIN: provjera oblika i ispravak tipičnih OCR grešaka."""
import re

VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")


def vin_ispravan(vin: str) -> bool:
    return bool(vin) and bool(VIN_RE.match(vin.strip().upper()))


def ocisti_vin(s: str) -> str:
    """Makni razmake i znakove; u VIN-u nema slova I, O, Q pa ih OCR-ov krivi
    pogodak ispravljamo u znamenke."""
    s = re.sub(r"[^A-Z0-9]", "", (s or "").upper())
    return s.translate(str.maketrans({"O": "0", "I": "1", "Q": "0"}))
