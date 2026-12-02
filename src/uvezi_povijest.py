"""Uvoz povijesti radova iz starih računa (data/raw/povijest_iz_racuna.csv) u bazu.

  python src/uvezi_povijest.py [putanja_do_csv]

Za svaki račun nastaje: vozilo (po registraciji, ili VIN-u), zatvoren arhivski nalog (izvor='racun') s kilometrima,
naplaćenim satima, odrađenim radovima (iz šifrarnika) i grupama dijelova. Stranka se NE upisuje (računi je ne sadrže
u ovom izvozu); povezuje se kasnije preko registracije iz CSV-a naloga. Uvoz je ponovljiv: račun s istim brojem
I istim datumom se ne uvozi dvaput (broj računa se ponavlja svake godine, npr. 1/R1/1 u 2024. i u 2025.). Računi kojima se registracije u dva polja ne slažu dobiju oznaku PROVJERITI.
"""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "src"))
import db
from ml_znacajke import lista, normaliziraj_marku


def uvezi(csv_putanja, tiho=False):
    d = pd.read_csv(csv_putanja, sep=";", encoding="utf-8-sig", dtype=str).fillna("")
    db.init_db()
    radovi = {r["sifra"]: r["naziv"] for r in db.sifrarnik()}
    grupe = {r["sifra"]: r["grupa"] for r in db.sifrarnik_dijelova()}
    nova_vozila = novi_nalozi = preskoceno = provjeriti = 0
    with db.connect() as c:
        postojeci = {(r["broj_racuna"], r["planirani_datum"]) for r in
                     c.execute("SELECT broj_racuna, planirani_datum FROM nalog WHERE broj_racuna IS NOT NULL")}
    for _, r in d.iterrows():
        kljuc = (r["broj_racuna"], r["datum"])
        if kljuc in postojeci:
            preskoceno += 1
            continue
        postojeci.add(kljuc)
        v = db.nadji_vozilo(r["registracija"], r["vin"])
        if v:
            vid = v["id"]
        else:
            vid = db.dodaj_vozilo(None, {
                "registracija": db.normaliziraj_registraciju(r["registracija"]) or None, "vin": r["vin"] or None,
                "marka": None if r["marka"] in ("", "NEPOZNATO") else normaliziraj_marku(r["marka"]),
                "model": r["model_tekst"] or None})
            nova_vozila += 1
        km = int(float(r["km"])) if r["km"] else None
        napomena = "PROVJERITI registraciju: u računu su dva različita podatka." if r["registracija_nesklad"] == "True" else ""
        provjeriti += bool(napomena)
        with db.connect() as c:
            nid = c.execute("""INSERT INTO nalog (vozilo_id, planirani_datum, status, napomena_vlasnika, km, otvoren_ts, zatvoren_ts,
                               izvor, broj_racuna, naplaceni_sati, opis_originalni)
                               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                            (vid, r["datum"], "zatvoren", napomena, km, r["datum"] + " 00:00:00", r["datum"] + " 00:00:00",
                             "racun", r["broj_racuna"], float(r["naplaceni_sati"] or 0) or None, r["opis_rada"])).lastrowid
            for sifra in lista(r["rad_sifre"]):
                c.execute("INSERT INTO nalog_rad (nalog_id, naziv, planiran, odradjen) VALUES (?,?,1,1)",
                          (nid, radovi.get(sifra, sifra)))
            for sifra in lista(r["dio_grupe"]):
                c.execute("INSERT INTO nalog_dio (nalog_id, grupa, naziv, status) VALUES (?,?,?,'ugradjeno')",
                          (nid, grupe.get(sifra, sifra), ""))
        novi_nalozi += 1
    rez = {"novih_vozila": nova_vozila, "novih_naloga": novi_nalozi, "preskoceno_vec_uvezenih": preskoceno,
           "za_provjeru_registracije": provjeriti}
    if not tiho:
        print(rez)
    return rez


if __name__ == "__main__":
    uvezi(sys.argv[1] if len(sys.argv) > 1 else ROOT / "data" / "raw" / "povijest_iz_racuna.csv")
