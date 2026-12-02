"""Priprema tablica za ručni upis točnih vrijednosti (za mjerenje točnosti OCR-a).

  python src/pripremi_oznake.py

Za mape data/images/dozvole, kilometri i vin:
  - pronađe duplikate (isti sadržaj datoteke, ne samo veličina) i izostavi ih iz tablice,
  - napravi ili dopuni data/ground_truth/<vrsta>_oznake.csv s nazivima slika i praznim stupcima za upis.
Već upisane vrijednosti se čuvaju. Ništa se ne briše ni ne premješta.
"""
import csv
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SLIKE = ROOT / "data" / "images"
OZNAKE = ROOT / "data" / "ground_truth"
STUPCI = {
    "dozvole": ["slika", "vin", "marka", "model", "tip_model", "datum_b", "obujam_cm3", "snaga_kw", "gorivo"],
    "kilometri": ["slika", "km", "tip_zaslona"],
    "vin": ["slika", "vin"],
}
NASTAVCI = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def otisak(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def pripremi(vrsta):
    mapa = SLIKE / vrsta
    datoteke = sorted(p for p in mapa.glob("*") if p.suffix.lower() in NASTAVCI) if mapa.exists() else []
    vidjeno, jedinstvene, duplikati = {}, [], []
    for p in datoteke:
        h = otisak(p)
        if h in vidjeno:
            duplikati.append((p.name, vidjeno[h]))
        else:
            vidjeno[h] = p.name
            jedinstvene.append(p.name)
    izlaz = OZNAKE / f"{vrsta}_oznake.csv"
    postojece = {}
    if izlaz.exists():
        sirovo = izlaz.read_bytes()
        try:
            tekst = sirovo.decode("utf-8-sig")
        except UnicodeDecodeError:
            tekst = sirovo.decode("cp1250")      # spremljeno iz Excela
        prvi = tekst.splitlines()[0] if tekst.strip() else ""
        sep = ";" if prvi.count(";") > prvi.count(",") else ","
        postojece = {r["slika"]: r for r in csv.DictReader(tekst.splitlines(), delimiter=sep) if r.get("slika")}
    OZNAKE.mkdir(parents=True, exist_ok=True)
    with open(izlaz, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=STUPCI[vrsta], extrasaction="ignore", delimiter=";")  # ; da se u Excelu otvori u stupcima
        w.writeheader()
        for ime in jedinstvene:
            w.writerow({**{s: "" for s in STUPCI[vrsta]}, **postojece.get(ime, {}), "slika": ime})
    print(f"{vrsta}: {len(datoteke)} slika, {len(jedinstvene)} jedinstvenih, {len(duplikati)} duplikata -> {izlaz.name}")
    for dup, original in duplikati:
        print(f"   duplikat: {dup}  (isto kao {original})")


if __name__ == "__main__":
    for v in STUPCI:
        pripremi(v)
