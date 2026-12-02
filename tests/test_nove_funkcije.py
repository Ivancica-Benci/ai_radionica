"""Nove funkcije baze (kalendar, unos unatrag, katalog dijelova, dijelovi i slike po radu):
   python tests/test_nove_funkcije.py"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "src"))
import db
from PIL import Image

tmp = Path(tempfile.mkdtemp())
db.DB_PATH, db.SLIKE_DIR = tmp / "t.db", tmp / "slike"
db.init_db()
vl = db.dodaj_korisnika("Vlasnik", "vlasnik")
m1, m2 = db.dodaj_korisnika("M1", "mehanicar"), db.dodaj_korisnika("M2", "mehanicar")
s = db.dodaj_stranku("Test", "091 000 0000")
v = db.dodaj_vozilo(s, {"registracija": "ZG1000AA", "vin": "WVGZZZ1TEST000001", "marka": "VW"})

# katalog: uvoz otpremnice i ponovni uvoz bez duplikata
redovi = [{"Sifra": "W712/95", "Naziv": "Filter ulja", "Cijena": "9,99"}, {"Sifra": "CU2939", "Naziv": "Filter kabine"}]
assert db.uvezi_otpremnicu(redovi, "Sifra", "Naziv", "Dobavljac") == 2
db.uvezi_otpremnicu(redovi, "Sifra", "Naziv", "Dobavljac")
assert len(db.katalog_dijelova()) == 2 and len(db.katalog_dijelova("kabine")) == 1
assert "9,99" not in str(db.katalog_dijelova())                      # cijena se ne sprema

# kalendar i filtriranje po mehaničaru
n1 = db.zakazi_nalog(v, "2026-12-01", [{"naziv": "Servis"}], "", vl, m1)
n2 = db.zakazi_nalog(v, "2026-12-01", [{"naziv": "Kočnice"}], "", vl, m2)
n3 = db.zakazi_nalog(v, "2026-12-01", [{"naziv": "Dijagnostika"}], "", vl, None)
assert [n["id"] for n in db.nalozi_za_dan("2026-12-01", m1)] == [n1, n3]
assert len(db.nalozi_u_razdoblju("2026-11-30", "2026-12-07")) == 3

# dijelovi, napomena i slika po radu
db.otvori_nalog(n1, m1, 100000)
rad = db.radovi_naloga(n1)[0]
k = db.katalog_dijelova("ulja")[0]
db.dodaj_dio(n1, m1, k["naziv"], k["sifra"], 1, rad_id=rad["id"], katalog_id=k["id"])
db.spremi_napomenu_rada(rad["id"], "ulje 4,8 L")
db.spremi_sliku(n1, v, "rad", Image.new("RGB", (100, 100)), rad_id=rad["id"])
assert len(db.dijelovi_rada(rad["id"])) == 1 and len(db.slike_rada(rad["id"])) == 1
db.oznaci_rad(rad["id"], True)
db.zatvori_nalog(n1, m1, 1.0)
try:
    db.spremi_napomenu_rada(rad["id"], "x"); raise SystemExit("zatvoren nalog se ne smije mijenjati")
except PermissionError:
    pass

# unos odrađenog posla unatrag
n4 = db.unesi_odradjeni_nalog(v, "2026-11-25", 98000, [{"naziv": "Pločice"}], [{"naziv": "Pločice prednje"}], 1.5, vl)
p = {n["id"]: n for n in db.povijest_vozila(v)}
assert p[n4]["status"] == "zatvoren" and p[n4]["izvor"] == "rucno" and len(p[n4]["dijelovi"]) == 1
assert db.zadnji_km(v)[0] == 100000
print("OK: katalog dijelova, kalendar, dijelovi po radu, unos unatrag")

# pretraga po telefonu, imenu, registraciji i VIN-u
assert [x["id"] for x in db.trazi_vozila("+385 91 000 0000")] == [v]
assert [x["id"] for x in db.trazi_vozila("zg-1000")] == [v]
assert [x["id"] for x in db.trazi_vozila("test")] == [v]               # ime stranke
assert db.trazi_vozila("TEST000001")[0]["id"] == v                        # VIN
assert len(db.trazi_stranke("091 000")) == 1 and db.trazi_vozila("nepostojece") == []
print("OK: pretraga po telefonu, imenu, registraciji i VIN-u")
v2 = db.dodaj_vozilo(s, {"registracija": "PŽ456CD", "marka": "RENAULT"})
assert [x["id"] for x in db.trazi_vozila("pž 456")] == [v2], "registracija sa Ž"
print("OK: registracija s hrvatskim slovima")

# prometne dozvole: trajno, stara i nova nakon promjene vlasnika
s2 = db.dodaj_stranku("Novi Vlasnik", "092 999 9999")
db.spremi_dozvolu(v, s, Image.new("RGB", (3000, 2000)), "podaci")
db.azuriraj_stranku_vozila(v, s2)
db.spremi_dozvolu(v, s2, Image.new("RGB", (3000, 2000)), "prednja")
dz = db.dozvole_vozila(v)
assert len(dz) == 2 and {d["ime_prezime"] for d in dz} == {"Test", "Novi Vlasnik"}
assert max(Image.open(dz[0]["putanja"]).size) == 1600
assert db.ocisti_slike_km(0) == 0 or all(Path(d["putanja"]).exists() for d in dz)   # čišćenje km ne dira dozvole
print("OK: prometne dozvole se čuvaju trajno, i stare i nove")
