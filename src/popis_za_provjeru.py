"""Popis starih računa kojima se registracija u dva polja računa ne slaže (oznaka PROVJERITI pri uvozu).

  python src/popis_za_provjeru.py

Sprema results/za_provjeru_registracije.csv (otvara se u Excelu). Datoteka sadrži podatke stranaka:
samo za internu uporabu, ne objavljuje se (u .gitignore).
"""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import db

IZLAZ = ROOT / "results" / "za_provjeru_registracije.csv"


def popis():
    with db.connect() as c:
        return c.execute("""
            SELECT n.broj_racuna AS "Broj računa", n.planirani_datum AS "Datum",
                   v.registracija AS "Registracija u bazi", v.vin AS "VIN",
                   TRIM(COALESCE(v.marka,'') || ' ' || COALESCE(v.model,'')) AS "Vozilo",
                   s.ime_prezime AS "Vlasnik", s.telefon AS "Telefon",
                   n.opis_originalni AS "Opis s računa", '' AS "Ispravna registracija (upišite)"
            FROM nalog n JOIN vozilo v ON v.id = n.vozilo_id
            LEFT JOIN stranka s ON s.id = v.stranka_id
            WHERE n.napomena_vlasnika LIKE 'PROVJERITI%'
            ORDER BY n.planirani_datum DESC""").fetchall()


if __name__ == "__main__":
    redovi = popis()
    IZLAZ.parent.mkdir(exist_ok=True)
    with open(IZLAZ, "w", newline="", encoding="utf-8-sig") as f:
        if redovi:
            w = csv.DictWriter(f, fieldnames=list(redovi[0]), delimiter=";")
            w.writeheader()
            w.writerows(redovi)
    print(f"Spremljeno {len(redovi)} redaka u {IZLAZ}")
