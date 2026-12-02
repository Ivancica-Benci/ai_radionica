"""Spajanje vozila, povijesti i stranaka na IZMIŠLJENIM podacima:  python tests/test_uvoz_kontakata.py"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "src"))
import db
import uvezi_kontakte_vozila as U

tmp = Path(tempfile.mkdtemp())
db.DB_PATH, db.SLIKE_DIR = tmp / "t.db", tmp / "slike"
(tmp / "vozila_CsvExportFile.CSV").write_text(
    "Šifra artikla;Naziv artikla;Marka;Naziv automobila;Registarski broj tablica;Broj šasije;Broj kilometara\n"
    "ZG100AA;WVGZZZ1TEST000001;VW;VOLKSWAGEN GOLF;ZG100AA;WVGZZZ1TEST000001;150000,00\n"
    "ZG200BB;VF1TEST0000000002;RENAULT;RENAULT CLIO;ZG 200-BB;VF1TEST0000000002;98000\n", encoding="utf-8-sig")
(tmp / "povijest_iz_racuna.csv").write_text(
    "broj_racuna;datum;registracija;registracija_nesklad;vin;marka;model_tekst;km;naplaceni_sati;nacin_placanja;rad_sifre;dio_grupe;opis_rada;opis_dijelova\n"
    "1/R1/1;2026-01-10;ZG100AA;False;;VW;;151000;1.5;gotovina;S01,S02;DS01;servis;ugr\n"
    "2/R1/1;2026-03-10;ZG300CC;False;;OPEL;;80000;2;kartica;M06;DM01;razvod;ugr\n", encoding="utf-8-sig")
(tmp / "racuni_CsvExportFile.CSV").write_text(
    ";Br.računa;Datum računa;Mj. troš.;Kupac;OIB;Telefon;E-mail;Partner ID;Za uplatu\n"
    "1.;1/R1/1;10.01.2026;ZG100AA;Ana Test;;091 111 1111;;101;100,00\n"
    "2.;2/R1/1;10.03.2026;ZG300CC;Obrt Primjer;12345678901;;;102;200,00\n"
    "3.;3/R1/1;10.04.2026;ZG100AA;Ivo Novi;;+385 92 222 2222;;103;50,00\n"
    "4.;4/R1/1;11.04.2026;;Bez Registracije;;;;104;10,00\n", encoding="utf-8-sig")
(tmp / "2024 CsvExportFile.CSV").write_text(            # godišnji izvoz: isti račun 1/R1/1 + jedan novi
    ";Br.računa;Datum računa;Mj. troš.;Kupac;OIB;Telefon;E-mail;Partner ID;Za uplatu\n"
    "1.;1/R1/1;10.01.2026;ZG100AA;Ana Test;;091 111 1111;;101;100,00\n"
    "2.;9/R1/1;05.05.2024;ZG400DD;Ana Test;;;ana@test.hr;101;80,00\n"
    "3.;2/R1/1;10.03.2024;;Isti Broj Druga Godina;;;;105;5,00\n"
    ";;;;;;;;;;;;višak stupaca u podnožju\n", encoding="utf-8-sig")
(tmp / "mjesta troska CsvExportFile.CSV").write_text(
    "Šifra;Opis;Status\nZG500EE;nešto;Aktivno\nZG100AA;golf;Aktivno\n", encoding="utf-8-sig")
(tmp / "klijenti vlasnici vozila CsvExportFile.CSV").write_text(
    "#;Šifra;Šifra kupca;Mjesto troška;Prezime,ime/Naziv;Ulica;Poštanski br./Mjesto;OIB\n"
    "1;;;ZG500EE;Test, Ana;Ulica 1;10000 Zagreb;\n"
    "2;;;ZG600FF;Novak, Marko;Put 2;44000 Sisak;99999999999\n"
    "3;;;ZG100AA;Test, Ana;;;\n", encoding="utf-8-sig")
(tmp / "OTPREMNICE").mkdir()
(tmp / "OTPREMNICE" / "HRSSHL0001.csv").write_text(
    "E-Šifra;E-Naziv;E-Opis;E-Količina;ECENAZAK\nOC123;Filter ulja;dugi opis;1;12,50\nAF9;Filter zraka;opis;2;20,00\n",
    encoding="utf-8-sig")
r = U.main(tmp, tmp / "povijest_iz_racuna.csv")
assert r["otpremnica_datoteka"] == 1 and r["dijelova_novih_u_katalogu"] == 2, r
assert db.katalog_dijelova("OC123")[0]["dobavljac"] == "HRSSHL" and "12,50" not in str(db.katalog_dijelova(""))
assert r["datoteka_racuna"] == 2 and r["racuna_ukupno"] == 6, r          # duplikat se ne broji dvaput, isti broj druge godine da
assert r["vozila_nova_iz_mjesta_troska"] == 1 and r["klijenti_novi"] == 1, r
assert r["klijenti_vozilo_vec_ima_drugog_vlasnika"] == 1, r               # ZG100AA ostaje Ivi (najnoviji račun)
ana = db.stranka(db.nadji_vozilo("ZG500EE")["stranka_id"])
assert ana["ime_prezime"] == "Ana Test" and ana["adresa"] == "Ulica 1, 10000 Zagreb" and ana["email"] == "ana@test.hr"
assert db.stranka(db.nadji_vozilo("ZG600FF")["stranka_id"])["oib"] == "99999999999"
db.azuriraj_stranku(ana["id"], {"telefon": "098 333 3333"})
assert "ZG500EE" in [x["registracija"] for x in db.trazi_vozila("098 333")]         # novi telefon odmah radi u pretrazi
try:
    db.azuriraj_stranku(ana["id"], {"telefon": "092 222 2222"}); assert False
except ValueError:
    pass                                                                    # telefon druge stranke se ne preuzima
r = {**r, "vozila_nova": r["vozila_nova"]}
assert r["vozila_nova"] == 2 and r["novih_naloga"] == 2 and r["stranke_nove"] == 5, r
assert r["racuna_bez_registracije"] == 2 and r["u_bazi_vozila"] == 6, r
v = db.nadji_vozilo("ZG100AA")
assert db.stranka(v["stranka_id"])["ime_prezime"] == "Ivo Novi"           # vlasnik s najnovijeg računa
assert v["km_iz_programa"] == 150000 and len(db.povijest_vozila(v["id"])) == 1
assert db.trazi_vozila("092 222")[0]["id"] == v["id"]                     # pretraga po telefonu radi nakon uvoza
assert "100,00" not in str(db.trazi_stranke("Ana"))                        # iznosi se ne uvoze
r2 = U.main(tmp, tmp / "povijest_iz_racuna.csv")
assert r2["vozila_nova"] == 0 and r2["novih_naloga"] == 0 and r2["stranke_nove"] == 0, r2
assert r2["dijelova_novih_u_katalogu"] == 0 and r2["klijenti_novi"] == 0 and r2["vozila_nova_iz_mjesta_troska"] == 0, r2   # ponovljivo
print("OK: spajanje vozila, povijesti, stranaka i klijenata (ponovljivo, bez iznosa)")
