"""Test tijeka rada na privremenoj bazi:  python tests/test_db.py"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "src"))
import db
from km_citac import provjeri_km
from PIL import Image

tmp = Path(tempfile.mkdtemp())
db.DB_PATH, db.SLIKE_DIR = tmp / "t.db", tmp / "slike"
db.init_db()
assert len(db.sifrarnik()) > 50 and len(db.sifrarnik_dijelova()) > 30, "šifrarnik nije učitan"
assert "Mali servis" in db.paketi()
vlasnik = db.dodaj_korisnika("Vlasnik", "vlasnik")
meh = db.dodaj_korisnika("Mehaničar 1", "mehanicar")

sid = db.dodaj_stranku("Test Stranka", "091 234 5678")
assert db.nadji_stranku("+385 91 234 5678")["id"] == sid
vid = db.dodaj_vozilo(sid, {"vin": "WVGZZZ1TEST000001", "marka": "VOLKSWAGEN", "model": "T-ROC"})
assert db.dodaj_vozilo(sid, {"vin": "WVGZZZ1TEST000001"}) == vid        # bez duplikata

nid = db.zakazi_nalog(vid, "2026-12-01", [{"naziv": "Mali servis", "parametri": "filter kabine"}], "javiti prije dodatnih radova", vlasnik)
assert [r["id"] for r in db.nalozi_za_dan("2026-12-01")] == [nid]

assert provjeri_km(100000, 99000)[0] == "ok" and provjeri_km(90000, 99000)[0] == "greska"
assert provjeri_km(300000, 99000, 30)[0] == "upozorenje"
db.otvori_nalog(nid, meh, 100000)
db.dodaj_dio(nid, meh, "Mann", "W712/95", 1, "OT-123", "ugradjeno", "Filter ulja")
db.dodaj_dio(nid, meh, "Filter zraka", "C27006", 1, "OT-123", "vraceno")
slika = Image.new("RGB", (4000, 3000), "gray")
db.spremi_sliku(nid, vid, "dio", slika)
assert max(Image.open(db.povijest_vozila(vid)[0]["slike"][0]["putanja"]).size) <= 1600

try:
    db.zatvori_nalog(nid, meh, 1.5); raise SystemExit("trebalo je odbiti (nema odrađenog rada)")
except ValueError:
    pass
rad = db.radovi_naloga(nid)[0]
db.oznaci_rad(rad["id"], True, "ulje 4,8 L 5W-30")
db.dodaj_napomenu(nid, meh, "Potrebna zamjena prednjih diskova", za_stranku=True)
db.zatvori_nalog(nid, meh, 1.5)
assert db.nalog(nid)["status"] == "zatvoren"
try:
    db.dodaj_dio(nid, meh, "x"); raise SystemExit("zatvoren nalog se ne smije mijenjati")
except PermissionError:
    pass
try:
    db.ponovno_otvori(nid, meh); raise SystemExit("mehaničar ne smije ponovno otvoriti")
except PermissionError:
    pass
db.ponovno_otvori(nid, vlasnik)
assert db.nalog(nid)["status"] == "u_radu"
assert len(db.napomene_za_obavijestiti()) == 1
p = db.povijest_vozila(vid)[0]
assert p["km"] == 100000 and p["mehanicar"] == "Mehaničar 1" and len(p["dijelovi"]) == 2
assert db.zadnji_km(vid)[0] == 100000
print("OK: tijek rada (zakazivanje, rad, dijelovi, slike, zatvaranje, ponovno otvaranje) prolazi")
