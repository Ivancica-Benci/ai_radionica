"""Čitanje kilometara s fotografije kontrolne ploče.

A (baseline): OCR cijele slike, uzmi najdulji niz znamenki. Ne zna razlikovati
              ukupne km od dnevnih, dosega, sata...
B (poboljšani): OCR nad više varijanti slike + pravila (4-7 znamenki, bez decimala,
              uz "km", ne potrošnja/sat/doseg) + glasanje među varijantama.
Uvijek uz potvrdu čovjeka i provjeru prema povijesti (provjeri_km)."""
import re
from collections import defaultdict

from ocr_common import ocr_tokeni, ucitaj_sliku

VARIJANTE = ["orig", "kontrast", "inv", "x2"]


def _redovi(tokeni):
    """Grupira riječi u retke po okomitom položaju."""
    redovi = []
    for t in sorted(tokeni, key=lambda t: t["cy"]):
        if redovi and abs(redovi[-1][-1]["cy"] - t["cy"]) <= 0.6 * max(t["h"], redovi[-1][-1]["h"]):
            redovi[-1].append(t)
        else:
            redovi.append([t])
    return [sorted(r, key=lambda t: t["x1"]) for r in redovi]


def regije_teksta(slika, maks=6):
    """Pronalazi svijetle/tamne vodoravne blokove znamenki (LCD zaslon) i vraća izrezke.
    Ovo je korak "gdje je broj na slici": OCR nad cijelom slikom miješa sve ostalo."""
    import cv2
    import numpy as np
    sivo = cv2.cvtColor(np.array(slika.convert("RGB")), cv2.COLOR_RGB2GRAY)
    H, W = sivo.shape
    sivo = cv2.GaussianBlur(sivo, (3, 3), 0)
    izrezi = []
    for inverzno in (False, True):
        _, bin_ = cv2.threshold(sivo, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        if inverzno:
            bin_ = 255 - bin_
        spojeno = cv2.morphologyEx(bin_, cv2.MORPH_CLOSE,
                                   cv2.getStructuringElement(cv2.MORPH_RECT, (max(int(W * 0.03), 5), 3)))
        konture, _ = cv2.findContours(spojeno, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in konture:
            x, y, w, h = cv2.boundingRect(c)
            if 0.02 * H <= h <= 0.25 * H and 2.0 <= w / h <= 14 and w >= 0.08 * W:
                izrezi.append((w * h, x, y, w, h))
    izrezi.sort(reverse=True)
    rezultat = []
    from PIL import Image
    for _, x, y, w, h in izrezi[:maks]:
        pad = int(0.25 * h)
        rezultat.append(slika.crop((max(x - pad, 0), max(y - pad, 0), min(x + w + pad, W), min(y + h + pad, H))))
    return rezultat


def baseline_A(putanja_ili_slika):
    tokeni, _ = ocr_tokeni(putanja_ili_slika)
    brojevi = re.findall(r"\d+", " ".join(t["text"] for t in tokeni))
    return int(max(brojevi, key=len)) if brojevi else None


def kandidati_iz_tokena(tokeni):
    """Vraća listu (vrijednost, ocjena) za jedan prolaz OCR-a."""
    rezultat = []
    for red in _redovi(tokeni):
        tekst = " ".join(t["text"] for t in red)
        t_low = tekst.lower()
        if "l/100" in t_low or "°c" in t_low or ":" in tekst or "km/h" in t_low:
            continue                                   # potrošnja, temperatura, sat, brzina
        # LCD zna razdvojiti znamenke ("3429 19"): spoji susjedne grupe u jedan broj
        spojeno = re.sub(r"(?<=\d) (?=\d)", "", tekst.replace("O", "0").replace("o", "0"))
        for m in re.finditer(r"(?<![\d.,])(\d{4,7})(?![\d]|[.,]\d)", spojeno):
            ocjena = 1.0 + 0.1 * len(m.group(1))
            if re.search(r"km", spojeno[m.end():m.end() + 4], re.I):
                ocjena += 2.0                          # broj odmah uz "km"
            rezultat.append((int(m.group(1)), ocjena))
    return rezultat


def citaj_km(putanja_ili_slika, varijante=VARIJANTE):
    """Vraća (km, pouzdanost 0-1, popis_glasova). km=None ako ništa nije nađeno."""
    slika = ucitaj_sliku(putanja_ili_slika)
    ocjene = defaultdict(float)
    glasovi = []
    # prolazi: cijela slika (s pravilima) i izrezane regije s brojevima (samo znamenke)
    prolazi = [("cijela:" + v, slika, v, 11, None) for v in varijante]
    for i, izrez in enumerate(regije_teksta(slika)):
        for v in ("kontrast", "inv"):
            prolazi.append((f"regija{i}:{v}", izrez, v, 7, "0123456789."))
    for naziv, img, v, psm, znakovi in prolazi:
        tokeni, _ = ocr_tokeni(img.resize((img.width * 2, img.height * 2)) if naziv.startswith("regija") else img,
                               varijanta=v, psm=psm, znakovi=znakovi)
        k = kandidati_iz_tokena(tokeni)
        if not k:
            continue
        # unutar jednog prolaza: najviša ocjena, pa najveći broj (ukupni km > dnevni)
        vrijednost, ocjena = max(k, key=lambda x: (x[1], x[0]))
        ocjene[vrijednost] += ocjena
        glasovi.append((naziv, vrijednost))
    if not ocjene:
        return None, 0.0, glasovi
    najbolji = max(ocjene, key=ocjene.get)
    slaganje = sum(1 for _, v in glasovi if v == najbolji) / max(len(glasovi), 1)
    return najbolji, round(slaganje, 2), glasovi


def provjeri_km(novi: int, zadnji: int | None = None, dana_od_zadnjeg: int | None = None):
    """Vraća (status, poruka). status: 'ok' | 'upozorenje' | 'greska'."""
    if novi is None or novi <= 0:
        return "greska", "Kilometri nisu upisani."
    if zadnji is None:
        return "ok", "Nema ranijeg zapisa za usporedbu."
    if novi < zadnji:
        return "greska", f"Manje od zadnjeg zapisa ({zadnji} km). Provjeri znamenke."
    razlika = novi - zadnji
    if dana_od_zadnjeg and dana_od_zadnjeg > 0 and razlika / dana_od_zadnjeg > 400:
        return "upozorenje", f"Neobičan skok: +{razlika} km u {dana_od_zadnjeg} dana."
    if razlika > 60000:
        return "upozorenje", f"Neobičan skok: +{razlika} km od zadnjeg zapisa."
    return "ok", f"+{razlika} km od zadnjeg zapisa."
