"""VIN s fotografije vozila (pločica ili vjetrobran) i uparivanje s današnjim terminima.

Čitanje "iz ničega" je nepouzdano (utisnuta kovina, odsjaj stakla), pa se pročitano
uspoređuje s VIN-ovima vozila zakazanih za taj dan: dovoljno je da se poklopi većina znakova."""
import difflib
import re

from ocr_common import ocr_tokeni, ucitaj_sliku
from vin_check import ocisti_vin

VARIJANTE = ["orig", "kontrast", "inv", "x2"]


def sirovi_nizovi(putanja_ili_slika, varijante=VARIJANTE):
    """Svi alfanumerički nizovi (>= 8 znakova) koje je OCR pronašao, iz svih varijanti."""
    slika = ucitaj_sliku(putanja_ili_slika)
    nizovi = []
    for v in varijante:
        tokeni, _ = ocr_tokeni(slika, varijanta=v)
        for t in tokeni:
            s = ocisti_vin(t["text"])
            if len(s) >= 8:
                nizovi.append(s)
        spojeno = ocisti_vin(" ".join(t["text"] for t in tokeni))
        nizovi.extend(m.group(0) for m in re.finditer(r"[A-HJ-NPR-Z0-9]{17}", spojeno))
    return nizovi


def sličnost(procitano: str, vin: str) -> float:
    """Najbolja sličnost: cijeli niz ili njegovi dijelovi (kraj VIN-a je najkorisniji)."""
    a, b = procitano.upper(), vin.upper()
    kandidati = [difflib.SequenceMatcher(None, a, b).ratio()]
    for n in (8, 11):
        if len(a) >= n:
            kandidati.append(difflib.SequenceMatcher(None, a[-n:], b[-n:]).ratio() * (n / 17) ** 0.5)
            kandidati.append(difflib.SequenceMatcher(None, a[:n], b[:n]).ratio() * (n / 17) ** 0.5)
    return max(kandidati)


def uskladi_s_terminima(nizovi, popis_vin, prag=0.75):
    """Vraća (vin, sličnost, razlika_prema_drugom) ili (None, najbolja, 0) ako nijedan
    VIN nije dovoljno sličan. Razlika prema drugom pokazuje je li poklapanje jednoznačno."""
    ocjene = []
    for vin in popis_vin:
        najbolja = max((sličnost(n, vin) for n in nizovi), default=0.0)
        ocjene.append((najbolja, vin))
    ocjene.sort(reverse=True)
    if not ocjene:
        return None, 0.0, 0.0
    prvi = ocjene[0]
    drugi = ocjene[1][0] if len(ocjene) > 1 else 0.0
    if prvi[0] < prag:
        return None, round(prvi[0], 2), 0.0
    return prvi[1], round(prvi[0], 2), round(prvi[0] - drugi, 2)
