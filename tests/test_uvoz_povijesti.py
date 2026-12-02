"""Uvoz povijesti iz računa na privremenu bazu:  python tests/test_uvoz_povijesti.py"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "src"))
import db
import uvezi_povijest

tmp = Path(tempfile.mkdtemp())
db.DB_PATH, db.SLIKE_DIR = tmp / "t.db", tmp / "slike"
csv = tmp / "p.csv"
csv.write_text(
    "broj_racuna;datum;registracija;registracija_nesklad;vin;marka;model_tekst;km;naplaceni_sati;nacin_placanja;rad_sifre;dio_grupe;opis_rada;opis_dijelova\n"
    "1/R1/1;2026-01-10;ZG 123-AB;False;;RENAULT;RENAULT CLIO;150000;1.5;gotovina;S01,S02;DS01,DS05;servis;ugr\n"
    "2/R1/1;2026-06-02;ZG123AB;False;;RENAULT;;158000;2;kartica;M06;DM01;razvod;ugr\n"
    "3/R1/1;2026-07-01;SK999XX;True;;NEPOZNATO;;;1;gotovina;D01;;dijag;\n"
    "1/R1/1;2024-03-05;ZG123AB;False;;RENAULT;;120000;1;gotovina;S01;DS01;servis;ugr\n", encoding="utf-8-sig")
r = uvezi_povijest.uvezi(csv, tiho=True)
# isti broj 1/R1/1 u 2024. i 2026. su DVA različita računa
assert r == {"novih_vozila": 2, "novih_naloga": 4, "preskoceno_vec_uvezenih": 0, "za_provjeru_registracije": 1}, r
assert uvezi_povijest.uvezi(csv, tiho=True)["preskoceno_vec_uvezenih"] == 4          # ponovljiv uvoz
v = db.nadji_vozilo("zg-123 ab")
p = db.povijest_vozila(v["id"])
assert len(p) == 3 and p[0]["km"] == 158000 and p[1]["naplaceni_sati"] == 1.5 and len(p[1]["radovi"]) == 2 and p[2]["km"] == 120000
assert db.zadnji_km(v["id"])[0] == 158000
print("OK: uvoz povijesti (vozila po registraciji, arhivski nalozi, ponovljivost)")
