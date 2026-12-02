"""Baza (SQLite): stranke, vozila, nalozi, radovi, dijelovi, slike, napomene, dnevnik.

Pravila:
- nalog: zakazan -> u_radu -> zatvoren. Zatvoren nalog je zaključan; ponovno ga otvara samo vlasnik.
- svaka promjena ide u dnevnik (tko, kada, što).
- slike se smanjuju (dulja stranica 1600 px, JPEG 80); slike kilometara brišu se nakon 30 dana,
  a broj km ostaje u bazi.
- cijene se NE spremaju u ovoj fazi, pa ih mehaničar ne može vidjeti.
"""
import csv
import re
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "radionica.db"
SLIKE_DIR = ROOT / "data" / "slike"
ULOGE = ("vlasnik", "mehanicar", "administrator")

SCHEMA = """
CREATE TABLE IF NOT EXISTS korisnik (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ime TEXT NOT NULL, uloga TEXT NOT NULL, pin TEXT
);
CREATE TABLE IF NOT EXISTS stranka (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ime_prezime TEXT, telefon TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS vozilo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stranka_id INTEGER REFERENCES stranka(id),
    registracija TEXT, vin TEXT UNIQUE, marka TEXT, model TEXT, tip_model TEXT,
    gorivo TEXT, snaga_kw REAL, obujam_cm3 REAL, datum_b TEXT
);
CREATE TABLE IF NOT EXISTS sifrarnik_radova (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sifra TEXT UNIQUE, sustav TEXT, naziv TEXT
);
CREATE TABLE IF NOT EXISTS sifrarnik_dijelova (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sifra TEXT UNIQUE, sustav TEXT, grupa TEXT
);
CREATE TABLE IF NOT EXISTS paket_rada (
    paket TEXT, sifra_rada TEXT
);
CREATE TABLE IF NOT EXISTS nalog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vozilo_id INTEGER NOT NULL REFERENCES vozilo(id),
    planirani_datum TEXT,
    status TEXT NOT NULL DEFAULT 'zakazan',   -- zakazan | u_radu | zatvoren
    napomena_vlasnika TEXT,
    mehanicar_id INTEGER REFERENCES korisnik(id),
    km INTEGER,
    otvoren_ts TEXT, zatvoren_ts TEXT,
    stvarni_sati REAL,
    izvor TEXT DEFAULT 'aplikacija',      -- aplikacija | racun (uvezeno iz starih računa)
    broj_racuna TEXT, naplaceni_sati REAL, opis_originalni TEXT
);
CREATE TABLE IF NOT EXISTS nalog_rad (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nalog_id INTEGER NOT NULL REFERENCES nalog(id),
    sifrarnik_id INTEGER REFERENCES sifrarnik_radova(id),
    naziv TEXT NOT NULL,            -- npr. "Zamjena ulja"
    parametri TEXT,                 -- npr. "4,8 L 5W-30 Castrol"
    napomena TEXT,
    planiran INTEGER DEFAULT 1,     -- 1 = upisao vlasnik, 0 = dodao mehaničar
    odradjen INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS nalog_dio (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nalog_id INTEGER NOT NULL REFERENCES nalog(id),
    grupa TEXT, naziv TEXT, sifra TEXT, kolicina REAL DEFAULT 1, otpremnica TEXT,
    status TEXT DEFAULT 'ugradjeno'  -- naruceno | stiglo | ugradjeno | vraceno
);
CREATE TABLE IF NOT EXISTS nalog_slika (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nalog_id INTEGER REFERENCES nalog(id), vozilo_id INTEGER REFERENCES vozilo(id),
    vrsta TEXT,                      -- dozvola | km | rad | dio | otpremnica
    putanja TEXT, nastala TEXT
);
CREATE TABLE IF NOT EXISTS napomena (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nalog_id INTEGER REFERENCES nalog(id), autor_id INTEGER REFERENCES korisnik(id),
    tekst TEXT, za_stranku INTEGER DEFAULT 0, stranka_obavijestena INTEGER DEFAULT 0, nastala TEXT
);
CREATE TABLE IF NOT EXISTS dio_katalog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sifra TEXT, naziv TEXT, grupa TEXT, dobavljac TEXT,
    izvor TEXT,                      -- rucno | otpremnica
    dokument TEXT, uvezeno TEXT,
    UNIQUE (sifra, dobavljac)
);
CREATE TABLE IF NOT EXISTS dnevnik (
    id INTEGER PRIMARY KEY AUTOINCREMENT, nalog_id INTEGER, korisnik_id INTEGER,
    ts TEXT, opis TEXT
);
"""


def _sada():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = lambda cur, row: {d[0]: row[i] for i, d in enumerate(cur.description)}
    c.execute("PRAGMA journal_mode=WAL")      # više istodobnih korisnika (mobiteli)
    c.execute("PRAGMA foreign_keys=ON")
    return c


def _migriraj(c):
    """Dodaj nove kolone u stariju bazu (ako je napravljena prije ove verzije)."""
    postojece = {r["name"] for r in c.execute("PRAGMA table_info(nalog)")}
    for kolona, tip in [("izvor", "TEXT DEFAULT 'aplikacija'"), ("broj_racuna", "TEXT"),
                        ("naplaceni_sati", "REAL"), ("opis_originalni", "TEXT")]:
        if kolona not in postojece:
            c.execute(f"ALTER TABLE nalog ADD COLUMN {kolona} {tip}")
    postojece = {r["name"] for r in c.execute("PRAGMA table_info(nalog_dio)")}
    for kolona, tip in [("grupa", "TEXT"), ("rad_id", "INTEGER"), ("katalog_id", "INTEGER")]:
        if kolona not in postojece:
            c.execute(f"ALTER TABLE nalog_dio ADD COLUMN {kolona} {tip}")
    postojece = {r["name"] for r in c.execute("PRAGMA table_info(nalog_slika)")}
    for kolona in ("rad_id", "stranka_id"):
        if kolona not in postojece:
            c.execute(f"ALTER TABLE nalog_slika ADD COLUMN {kolona} INTEGER")
    postojece = {r["name"] for r in c.execute("PRAGMA table_info(stranka)")}
    for kolona in ("oib", "email", "partner_id", "adresa"):
        if kolona not in postojece:
            c.execute(f"ALTER TABLE stranka ADD COLUMN {kolona} TEXT")
    postojece = {r["name"] for r in c.execute("PRAGMA table_info(vozilo)")}
    if "km_iz_programa" not in postojece:
        c.execute("ALTER TABLE vozilo ADD COLUMN km_iz_programa INTEGER")
    postojece = {r["name"] for r in c.execute("PRAGMA table_info(nalog_rad)")}
    if "napomena_mehanicara" not in postojece:
        c.execute("ALTER TABLE nalog_rad ADD COLUMN napomena_mehanicara TEXT")


def init_db(ucitaj_sifrarnik=True):
    with connect() as c:
        c.executescript(SCHEMA)
        _migriraj(c)
    if not ucitaj_sifrarnik:
        return
    cfg = ROOT / "config"
    with connect() as c:
        for datoteka, sql, polja in [
            ("sifrarnik_radova.csv", "INSERT OR IGNORE INTO sifrarnik_radova (sifra, sustav, naziv) VALUES (?,?,?)",
             ("sifra", "sustav", "naziv")),
            ("sifrarnik_dijelova.csv", "INSERT OR IGNORE INTO sifrarnik_dijelova (sifra, sustav, grupa) VALUES (?,?,?)",
             ("sifra", "sustav", "grupa_dijelova")),
        ]:
            f = cfg / datoteka
            if f.exists():
                with open(f, encoding="utf-8") as fh:
                    for r in csv.DictReader(fh):
                        c.execute(sql, [r[k] for k in polja])
        f = cfg / "paketi.csv"
        if f.exists() and not c.execute("SELECT 1 FROM paket_rada LIMIT 1").fetchone():
            with open(f, encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    c.execute("INSERT INTO paket_rada (paket, sifra_rada) VALUES (?,?)", (r["paket"], r["sifra_rada"]))


def _provjeri_otvoren(c, nalog_id):
    """Zatvoren nalog je zaključan: mijenja se tek nakon što ga vlasnik ponovno otvori."""
    n = c.execute("SELECT status FROM nalog WHERE id=?", (nalog_id,)).fetchone()
    if n is None:
        raise ValueError("Nalog ne postoji.")
    if n["status"] == "zatvoren":
        raise PermissionError("Zatvoren nalog može mijenjati samo vlasnik nakon ponovnog otvaranja.")


def _dnevnik(c, nalog_id, korisnik_id, opis):
    c.execute("INSERT INTO dnevnik (nalog_id, korisnik_id, ts, opis) VALUES (?,?,?,?)",
              (nalog_id, korisnik_id, _sada(), opis))


# ---------- korisnici, stranke, vozila ----------
def dodaj_korisnika(ime, uloga, pin=""):
    assert uloga in ULOGE, uloga
    with connect() as c:
        return c.execute("INSERT INTO korisnik (ime, uloga, pin) VALUES (?,?,?)", (ime, uloga, pin)).lastrowid


def korisnici():
    with connect() as c:
        return c.execute("SELECT * FROM korisnik ORDER BY ime").fetchall()


def normaliziraj_telefon(broj):
    """091 234 5678 / +385 91 234 5678 / 0038591... -> 385912345678"""
    d = re.sub(r"\D", "", broj or "")
    if d.startswith("00385"):
        d = d[2:]
    elif d.startswith("0"):
        d = "385" + d[1:]
    return d


def nadji_stranku(telefon):
    with connect() as c:
        return c.execute("SELECT * FROM stranka WHERE telefon=?", (normaliziraj_telefon(telefon),)).fetchone()


def dodaj_stranku(ime_prezime, telefon):
    with connect() as c:
        return c.execute("INSERT INTO stranka (ime_prezime, telefon) VALUES (?,?)",
                         (ime_prezime, normaliziraj_telefon(telefon))).lastrowid


def vozila_stranke(stranka_id):
    with connect() as c:
        return c.execute("SELECT * FROM vozilo WHERE stranka_id=?", (stranka_id,)).fetchall()


VOZILO_POLJA = ["registracija", "vin", "marka", "model", "tip_model", "gorivo",
                "snaga_kw", "obujam_cm3", "datum_b"]


def dodaj_vozilo(stranka_id, podaci):
    """Ako vozilo s tim VIN-om već postoji, vrati njegov id (bez dupliciranja)."""
    with connect() as c:
        if podaci.get("vin"):
            p = c.execute("SELECT id FROM vozilo WHERE vin=?", (podaci["vin"],)).fetchone()
            if p:
                return p["id"]
        return c.execute(
            f"INSERT INTO vozilo (stranka_id,{','.join(VOZILO_POLJA)}) VALUES (?,{','.join('?' * len(VOZILO_POLJA))})",
            [stranka_id] + [podaci.get(k) or None for k in VOZILO_POLJA]).lastrowid


def normaliziraj_registraciju(r):
    return re.sub(r"[^A-Z0-9ŠĐČĆŽ]", "", (r or "").upper())


def nadji_vozilo(registracija="", vin=""):
    with connect() as c:
        if vin:
            r = c.execute("SELECT * FROM vozilo WHERE vin=?", (vin,)).fetchone()
            if r:
                return r
        reg = normaliziraj_registraciju(registracija)
        if reg:
            return c.execute("SELECT * FROM vozilo WHERE REPLACE(REPLACE(UPPER(registracija),' ',''),'-','')=?", (reg,)).fetchone()
    return None


def vozilo(vozilo_id):
    with connect() as c:
        return c.execute("SELECT * FROM vozilo WHERE id=?", (vozilo_id,)).fetchone()


# ---------- nalozi ----------
def sifrarnik():
    with connect() as c:
        return c.execute("SELECT * FROM sifrarnik_radova ORDER BY sustav, sifra").fetchall()


def sifrarnik_dijelova():
    with connect() as c:
        return c.execute("SELECT * FROM sifrarnik_dijelova ORDER BY sustav, sifra").fetchall()


def paketi():
    """{naziv paketa: [šifre radova]}"""
    with connect() as c:
        rez = {}
        for r in c.execute("SELECT paket, sifra_rada FROM paket_rada"):
            rez.setdefault(r["paket"], []).append(r["sifra_rada"])
        return rez


def zakazi_nalog(vozilo_id, datum, radovi, napomena_vlasnika="", korisnik_id=None, mehanicar_id=None):
    """radovi: lista rječnika {sifrarnik_id?, naziv, parametri?, napomena?}"""
    with connect() as c:
        nid = c.execute("INSERT INTO nalog (vozilo_id, planirani_datum, napomena_vlasnika, mehanicar_id) VALUES (?,?,?,?)",
                        (vozilo_id, datum, napomena_vlasnika, mehanicar_id)).lastrowid
        for r in radovi:
            c.execute("INSERT INTO nalog_rad (nalog_id, sifrarnik_id, naziv, parametri, napomena, planiran) VALUES (?,?,?,?,?,1)",
                      (nid, r.get("sifrarnik_id"), r["naziv"], r.get("parametri", ""), r.get("napomena", "")))
        _dnevnik(c, nid, korisnik_id, f"Zakazan nalog za {datum}")
        return nid


def nalozi_za_dan(datum, mehanicar_id=None):
    """Nezatvoreni nalozi za dan. Uz mehanicar_id: samo njegovi i oni koji još nisu dodijeljeni."""
    sql = """SELECT n.*, v.vin, v.registracija, v.marka, v.model
             FROM nalog n JOIN vozilo v ON v.id=n.vozilo_id
             WHERE n.planirani_datum=? AND n.status!='zatvoren'"""
    par = [datum]
    if mehanicar_id is not None:
        sql += " AND (n.mehanicar_id=? OR n.mehanicar_id IS NULL)"
        par.append(mehanicar_id)
    with connect() as c:
        return c.execute(sql + " ORDER BY n.id", par).fetchall()


def nalog(nalog_id):
    with connect() as c:
        return c.execute("SELECT * FROM nalog WHERE id=?", (nalog_id,)).fetchone()


def radovi_naloga(nalog_id):
    with connect() as c:
        return c.execute("SELECT * FROM nalog_rad WHERE nalog_id=? ORDER BY id", (nalog_id,)).fetchall()


def dijelovi_naloga(nalog_id):
    with connect() as c:
        return c.execute("SELECT * FROM nalog_dio WHERE nalog_id=? ORDER BY id", (nalog_id,)).fetchall()


def zadnji_km(vozilo_id):
    """(km, datum) zadnjeg zapisa za vozilo ili (None, None)."""
    with connect() as c:
        r = c.execute("""SELECT km, COALESCE(zatvoren_ts, otvoren_ts) AS ts FROM nalog
                         WHERE vozilo_id=? AND km IS NOT NULL ORDER BY km DESC LIMIT 1""", (vozilo_id,)).fetchone()
    return (r["km"], r["ts"]) if r else (None, None)


def otvori_nalog(nalog_id, mehanicar_id, km):
    with connect() as c:
        n = c.execute("SELECT status FROM nalog WHERE id=?", (nalog_id,)).fetchone()
        if n is None or n["status"] == "zatvoren":
            raise ValueError("Nalog je zatvoren ili ne postoji.")
        c.execute("""UPDATE nalog SET status='u_radu', mehanicar_id=?, km=?,
                     otvoren_ts=COALESCE(otvoren_ts, ?) WHERE id=?""", (mehanicar_id, km, _sada(), nalog_id))
        _dnevnik(c, nalog_id, mehanicar_id, f"Početak rada, km={km}")


def dodaj_dio(nalog_id, korisnik_id, naziv, sifra="", kolicina=1, otpremnica="", status="ugradjeno", grupa="",
              rad_id=None, katalog_id=None):
    with connect() as c:
        _provjeri_otvoren(c, nalog_id)
        did = c.execute("""INSERT INTO nalog_dio (nalog_id, grupa, naziv, sifra, kolicina, otpremnica, status, rad_id, katalog_id)
                           VALUES (?,?,?,?,?,?,?,?,?)""",
                        (nalog_id, grupa, naziv, sifra, kolicina, otpremnica, status, rad_id, katalog_id)).lastrowid
        _dnevnik(c, nalog_id, korisnik_id, f"Dio: {naziv} {sifra} ({status})")
        return did


def dodaj_rad(nalog_id, korisnik_id, naziv, parametri="", napomena=""):
    with connect() as c:
        _provjeri_otvoren(c, nalog_id)
        rid = c.execute("INSERT INTO nalog_rad (nalog_id, naziv, parametri, napomena, planiran, odradjen) VALUES (?,?,?,?,0,1)",
                        (nalog_id, naziv, parametri, napomena)).lastrowid
        _dnevnik(c, nalog_id, korisnik_id, f"Dodan rad: {naziv}")
        return rid


def oznaci_rad(rad_id, odradjen, parametri=None):
    with connect() as c:
        r = c.execute("SELECT nalog_id FROM nalog_rad WHERE id=?", (rad_id,)).fetchone()
        if r:
            _provjeri_otvoren(c, r["nalog_id"])
        if parametri is None:
            c.execute("UPDATE nalog_rad SET odradjen=? WHERE id=?", (int(odradjen), rad_id))
        else:
            c.execute("UPDATE nalog_rad SET odradjen=?, parametri=? WHERE id=?", (int(odradjen), parametri, rad_id))


def dodaj_napomenu(nalog_id, autor_id, tekst, za_stranku=False):
    with connect() as c:
        _provjeri_otvoren(c, nalog_id)
        c.execute("INSERT INTO napomena (nalog_id, autor_id, tekst, za_stranku, nastala) VALUES (?,?,?,?,?)",
                  (nalog_id, autor_id, tekst, int(za_stranku), _sada()))
        _dnevnik(c, nalog_id, autor_id, "Napomena" + (" za stranku" if za_stranku else ""))


def napomene_za_obavijestiti():
    with connect() as c:
        return c.execute("SELECT * FROM napomena WHERE za_stranku=1 AND stranka_obavijestena=0").fetchall()


def oznaci_obavijesten(napomena_id):
    with connect() as c:
        c.execute("UPDATE napomena SET stranka_obavijestena=1 WHERE id=?", (napomena_id,))


def zatvori_nalog(nalog_id, korisnik_id, stvarni_sati):
    with connect() as c:
        if not c.execute("SELECT 1 FROM nalog_rad WHERE nalog_id=? AND odradjen=1", (nalog_id,)).fetchone():
            raise ValueError("Označi barem jedan odrađeni rad prije zatvaranja naloga.")
        if stvarni_sati is None or stvarni_sati <= 0:
            raise ValueError("Upiši stvarne sate rada.")
        c.execute("UPDATE nalog SET status='zatvoren', zatvoren_ts=?, stvarni_sati=? WHERE id=?",
                  (_sada(), stvarni_sati, nalog_id))
        _dnevnik(c, nalog_id, korisnik_id, f"Zatvoren nalog, stvarni sati={stvarni_sati}")


def ponovno_otvori(nalog_id, korisnik_id):
    with connect() as c:
        u = c.execute("SELECT uloga FROM korisnik WHERE id=?", (korisnik_id,)).fetchone()
        if not u or u["uloga"] != "vlasnik":
            raise PermissionError("Nalog može ponovno otvoriti samo vlasnik.")
        c.execute("UPDATE nalog SET status='u_radu', zatvoren_ts=NULL WHERE id=?", (nalog_id,))
        _dnevnik(c, nalog_id, korisnik_id, "Nalog ponovno otvoren")


# ---------- slike ----------
def spremi_sliku(nalog_id, vozilo_id, vrsta, slika_ili_putanja, maks=1600, kvaliteta=80, rad_id=None):
    """Smanji sliku (dulja stranica <= maks px, JPEG) i spremi u data/slike/<vozilo>/<nalog>/."""
    from PIL import Image, ImageOps
    img = slika_ili_putanja if isinstance(slika_ili_putanja, Image.Image) else Image.open(slika_ili_putanja)
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((maks, maks))
    mapa = SLIKE_DIR / str(vozilo_id) / str(nalog_id or "bez_naloga")
    mapa.mkdir(parents=True, exist_ok=True)
    putanja = mapa / f"{vrsta}_{datetime.now():%Y%m%d_%H%M%S_%f}.jpg"
    img.save(putanja, "JPEG", quality=kvaliteta, optimize=True)
    with connect() as c:
        return c.execute("INSERT INTO nalog_slika (nalog_id, vozilo_id, vrsta, putanja, nastala, rad_id) VALUES (?,?,?,?,?,?)",
                         (nalog_id, vozilo_id, vrsta, str(putanja), _sada(), rad_id)).lastrowid


def ocisti_slike_km(dana=30):
    """Briše slike kilometara starije od `dana`. Vrijednost km ostaje u tablici nalog."""
    granica = (datetime.now() - timedelta(days=dana)).strftime("%Y-%m-%d %H:%M:%S")
    obrisano = 0
    with connect() as c:
        for r in c.execute("SELECT id, putanja FROM nalog_slika WHERE vrsta='km' AND nastala < ?", (granica,)).fetchall():
            Path(r["putanja"]).unlink(missing_ok=True)
            c.execute("DELETE FROM nalog_slika WHERE id=?", (r["id"],))
            obrisano += 1
    return obrisano


# ---------- povijest vozila ----------
def povijest_vozila(vozilo_id):
    """Zatvoreni i aktivni nalozi vozila s radovima, dijelovima i mehaničarem (najnoviji prvi)."""
    with connect() as c:
        rezultat = []
        for n in c.execute("""SELECT n.*, k.ime AS mehanicar FROM nalog n LEFT JOIN korisnik k ON k.id=n.mehanicar_id
                              WHERE n.vozilo_id=? ORDER BY COALESCE(n.zatvoren_ts, n.otvoren_ts, n.planirani_datum) DESC""",
                           (vozilo_id,)).fetchall():
            d = dict(n)
            d["radovi"] = [dict(r) for r in c.execute("SELECT * FROM nalog_rad WHERE nalog_id=? AND odradjen=1", (n["id"],))]
            d["dijelovi"] = [dict(r) for r in c.execute("SELECT * FROM nalog_dio WHERE nalog_id=?", (n["id"],))]
            d["slike"] = [dict(r) for r in c.execute("SELECT * FROM nalog_slika WHERE nalog_id=?", (n["id"],))]
            rezultat.append(d)
        return rezultat


# ---------- radovi: napomena mehaničara, dijelovi i slike po radu ----------
def spremi_napomenu_rada(rad_id, tekst):
    with connect() as c:
        r = c.execute("SELECT nalog_id FROM nalog_rad WHERE id=?", (rad_id,)).fetchone()
        if r:
            _provjeri_otvoren(c, r["nalog_id"])
        c.execute("UPDATE nalog_rad SET napomena_mehanicara=? WHERE id=?", (tekst, rad_id))


def dijelovi_rada(rad_id):
    with connect() as c:
        return c.execute("SELECT * FROM nalog_dio WHERE rad_id=? ORDER BY id", (rad_id,)).fetchall()


def slike_rada(rad_id):
    with connect() as c:
        return c.execute("SELECT * FROM nalog_slika WHERE rad_id=? ORDER BY id", (rad_id,)).fetchall()


# ---------- katalog dijelova (otpremnice dobavljača i ručni unos) ----------
def dodaj_u_katalog(sifra, naziv, grupa="", dobavljac="", izvor="rucno", dokument=""):
    """Dodaje dio u katalog; ako ista šifra istog dobavljača već postoji, osvježi naziv i grupu."""
    sifra, naziv = (sifra or "").strip(), (naziv or "").strip()
    if not sifra and not naziv:
        return None
    with connect() as c:
        c.execute("""INSERT INTO dio_katalog (sifra, naziv, grupa, dobavljac, izvor, dokument, uvezeno)
                     VALUES (?,?,?,?,?,?,?)
                     ON CONFLICT (sifra, dobavljac) DO UPDATE SET naziv=excluded.naziv,
                         grupa=COALESCE(NULLIF(excluded.grupa,''), dio_katalog.grupa)""",
                  (sifra, naziv, grupa, (dobavljac or "").strip(), izvor, dokument, _sada()))
        return c.execute("SELECT id FROM dio_katalog WHERE sifra=? AND dobavljac=?", (sifra, (dobavljac or "").strip())).fetchone()["id"]


def uvezi_otpremnicu(redovi, stupac_sifra, stupac_naziv, dobavljac="", stupac_grupa=None, dokument=""):
    """redovi: lista rječnika (npr. iz CSV-a). Uvozi samo šifru, naziv i grupu; cijene i kupca ne čita."""
    novih = 0
    for r in redovi:
        if dodaj_u_katalog(str(r.get(stupac_sifra, "") or ""), str(r.get(stupac_naziv, "") or ""),
                           str(r.get(stupac_grupa, "") or "") if stupac_grupa else "", dobavljac, "otpremnica", dokument):
            novih += 1
    return novih


def katalog_dijelova(upit=""):
    with connect() as c:
        u = f"%{(upit or '').upper()}%"
        return c.execute("""SELECT * FROM dio_katalog WHERE UPPER(sifra) LIKE ? OR UPPER(naziv) LIKE ? OR UPPER(COALESCE(grupa,'')) LIKE ?
                            ORDER BY grupa, naziv""", (u, u, u)).fetchall()


# ---------- kalendar i unos unatrag ----------
def nalozi_u_razdoblju(od, do, i_zatvoreni=True):
    with connect() as c:
        return c.execute(f"""SELECT n.*, v.vin, v.registracija, v.marka, v.model, k.ime AS mehanicar, s.ime_prezime, s.telefon
                             FROM nalog n JOIN vozilo v ON v.id=n.vozilo_id
                             LEFT JOIN korisnik k ON k.id=n.mehanicar_id LEFT JOIN stranka s ON s.id=v.stranka_id
                             WHERE n.planirani_datum BETWEEN ? AND ? {'' if i_zatvoreni else "AND n.status!='zatvoren'"}
                             ORDER BY n.planirani_datum, n.id""", (od, do)).fetchall()


def unesi_odradjeni_nalog(vozilo_id, datum, km, radovi, dijelovi, sati, korisnik_id, napomena="", mehanicar_id=None):
    """Upis posla koji je već odrađen (npr. prije par dana): odmah zatvoren nalog u povijesti vozila.
    radovi: [{sifrarnik_id?, naziv, parametri?}], dijelovi: [{naziv, sifra?, grupa?, kolicina?, katalog_id?}]"""
    if not radovi:
        raise ValueError("Upiši barem jedan rad.")
    ts = f"{datum} 00:00:00"
    with connect() as c:
        nid = c.execute("""INSERT INTO nalog (vozilo_id, planirani_datum, status, napomena_vlasnika, mehanicar_id, km,
                           otvoren_ts, zatvoren_ts, stvarni_sati, izvor) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (vozilo_id, datum, "zatvoren", napomena, mehanicar_id, km or None, ts, ts, sati or None, "rucno")).lastrowid
        for r in radovi:
            c.execute("INSERT INTO nalog_rad (nalog_id, sifrarnik_id, naziv, parametri, planiran, odradjen) VALUES (?,?,?,?,1,1)",
                      (nid, r.get("sifrarnik_id"), r["naziv"], r.get("parametri", "")))
        for d in dijelovi or []:
            c.execute("""INSERT INTO nalog_dio (nalog_id, grupa, naziv, sifra, kolicina, status, katalog_id)
                         VALUES (?,?,?,?,?,'ugradjeno',?)""",
                      (nid, d.get("grupa", ""), d.get("naziv", ""), d.get("sifra", ""), d.get("kolicina", 1), d.get("katalog_id")))
        _dnevnik(c, nid, korisnik_id, f"Naknadno upisan odrađeni posao od {datum}")
        return nid


def azuriraj_stranku_vozila(vozilo_id, stranka_id):
    """Vozilo prelazi novom vlasniku (npr. kad se postojeći VIN pojavi kod druge stranke)."""
    with connect() as c:
        c.execute("UPDATE vozilo SET stranka_id=? WHERE id=?", (stranka_id, vozilo_id))


STRANKA_POLJA = ["ime_prezime", "telefon", "email", "oib", "adresa"]


def azuriraj_stranku(stranka_id, polja):
    """Ispravak ili dopuna podataka stranke iz obrasca (npr. telefon koji prije nismo imali)."""
    p = {k: (str(v).strip() or None) for k, v in polja.items() if k in STRANKA_POLJA}
    if "telefon" in p and p["telefon"]:
        p["telefon"] = normaliziraj_telefon(p["telefon"])
    if not p:
        return
    with connect() as c:
        if p.get("telefon"):
            drugi = c.execute("SELECT ime_prezime FROM stranka WHERE telefon=? AND id!=?", (p["telefon"], stranka_id)).fetchone()
            if drugi:
                raise ValueError(f"Taj telefon već ima stranka {drugi['ime_prezime']}.")
        c.execute(f"UPDATE stranka SET {', '.join(k + '=?' for k in p)} WHERE id=?", [*p.values(), stranka_id])


def zadnji_posjet(vozilo_id):
    with connect() as c:
        return c.execute("""SELECT planirani_datum, km FROM nalog WHERE vozilo_id=? AND status='zatvoren'
                            ORDER BY planirani_datum DESC LIMIT 1""", (vozilo_id,)).fetchone()


# ---------- pretraga ----------
def stranka(stranka_id):
    with connect() as c:
        return c.execute("SELECT * FROM stranka WHERE id=?", (stranka_id,)).fetchone()


def _uvjet_pretrage(upit):
    """Jedan upit traži po registraciji, VIN-u, imenu i telefonu (bez obzira na razmake i +385)."""
    u = (upit or "").strip().upper()
    reg = normaliziraj_registraciju(u)
    tel = normaliziraj_telefon(u) if sum(ch.isdigit() for ch in u) >= 5 else ""
    tel = tel[3:] if tel.startswith("385") else tel          # traži i bez pozivnog broja
    return u, reg, tel


def trazi_vozila(upit, limit=30):
    u, reg, tel = _uvjet_pretrage(upit)
    if not u:
        return []
    with connect() as c:
        return c.execute("""SELECT v.*, s.ime_prezime, s.telefon FROM vozilo v LEFT JOIN stranka s ON s.id=v.stranka_id
                            WHERE (? != '' AND REPLACE(REPLACE(UPPER(v.registracija),' ',''),'-','') LIKE ?)
                               OR UPPER(v.vin) LIKE ? OR UPPER(s.ime_prezime) LIKE ?
                               OR (? != '' AND s.telefon LIKE ?)
                            ORDER BY v.registracija LIMIT ?""",
                         (reg, f"%{reg}%", f"%{u}%", f"%{u}%", tel, f"%{tel}%", limit)).fetchall()


def trazi_stranke(upit, limit=10):
    u, _, tel = _uvjet_pretrage(upit)
    if not u:
        return []
    with connect() as c:
        return c.execute("""SELECT * FROM stranka WHERE UPPER(ime_prezime) LIKE ? OR (? != '' AND telefon LIKE ?)
                            ORDER BY ime_prezime LIMIT ?""", (f"%{u}%", tel, f"%{tel}%", limit)).fetchall()


# ---------- prometne dozvole (trajno, samo interno) ----------
def spremi_dozvolu(vozilo_id, stranka_id, slika, strana):
    """Fotografija prometne dozvole čuva se TRAJNO uz vozilo i vlasnika u tom trenutku, pa nakon promjene
    vlasnika postoje i stara i nova dozvola. strana: 'podaci' (strana s podacima o vozilu) | 'prednja'.
    Smanjeno na 1600 px (JPEG 75), oko 200-400 KB, tekst ostaje čitljiv. Samo za internu uporabu radionice."""
    assert strana in ("podaci", "prednja"), strana
    sid = spremi_sliku(None, vozilo_id, f"dozvola_{strana}", slika, maks=1600, kvaliteta=75)
    with connect() as c:
        c.execute("UPDATE nalog_slika SET stranka_id=? WHERE id=?", (stranka_id, sid))
    return sid


def dozvole_vozila(vozilo_id):
    """Sve spremljene dozvole vozila, najnovije prve, s imenom vlasnika u trenutku slikanja."""
    with connect() as c:
        return c.execute("""SELECT ns.*, s.ime_prezime FROM nalog_slika ns LEFT JOIN stranka s ON s.id=ns.stranka_id
                            WHERE ns.vozilo_id=? AND ns.vrsta LIKE 'dozvola_%' ORDER BY ns.nastala DESC""",
                         (vozilo_id,)).fetchall()
