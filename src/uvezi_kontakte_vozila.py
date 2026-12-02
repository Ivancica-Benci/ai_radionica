"""Spajanje postojećih podataka radionice u bazu aplikacije, da povijest postoji od prvog dana.

  python src/uvezi_kontakte_vozila.py "<mapa 'podaci za ai'>"

Redoslijed (svaki korak je ponovljiv: ništa se ne duplicira):
  1. VOZILA iz izvoza programa (vozila_CsvExportFile.CSV ili "VIN,km, vozila.csv"):
     registracija, VIN, marka/model, zadnji km iz programa.
  2. POVIJEST RADOVA iz e-računa (povijest_iz_racuna.csv, nastaje sa src/priprema_racuna.py):
     zatvoreni arhivski nalozi s radovima, dijelovima, km i satima (src/uvezi_povijest.py).
  3. MJESTA TROŠKA (mjesta troska CsvExportFile.CSV): u programu je "mjesto troška" registracija vozila,
     pa se svako dodaje kao vozilo (ako ga još nema).
  4. STRANKE iz popisa računa (racuni_CsvExportFile.CSV i godišnji izvozi "2021 CsvExportFile.CSV" ...):
     kupac, telefon, OIB, e-mail, Partner ID. Vozilo se povezuje s kupcem preko registracije u stupcu
     "Mj. troš."; ako je vozilo imalo više kupaca, vlasnik je kupac s najnovijeg računa.
  5. KLIJENTI (klijenti vlasnici vozila CsvExportFile.CSV): ime/naziv, adresa, OIB i "Mjesto troška"
     (registracija). Dopunjuje postojeće stranke (po OIB-u, šifri kupca ili imenu) i povezuje vozila
     koja još nemaju vlasnika.
Iznosi, adrese i ostali stupci se NE uvoze. Ono što se ne može povezati (npr. račun bez registracije)
ostaje nepovezano i broji se u izvještaju.
"""
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "src"))
import db
from ml_znacajke import normaliziraj_marku
from vin_check import vin_ispravan


def citaj_csv(putanja):
    """Izvozi programa: ; ili , kao razdvojnik (zaglavlje može sadržavati zarez, npr. 'Prezime,ime/Naziv')."""
    for enc in ("utf-8-sig", "cp1250"):
        try:
            with open(putanja, encoding=enc) as f:
                prvi = f.readline()
            sep = ";" if prvi.count(";") >= prvi.count(",") and ";" in prvi else ","
            return pd.read_csv(putanja, sep=sep, encoding=enc, dtype=str, on_bad_lines="skip").fillna("")
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Ne mogu pročitati {putanja}")


def stupac(df, *imena):
    """Prvi postojeći stupac od navedenih (izvozi se razlikuju u nazivima)."""
    for i in imena:
        if i in df.columns:
            return df[i].fillna("").astype(str).str.strip()   # pandas 3: prazno ostaje NaN i nakon astype(str)
    return pd.Series([""] * len(df), index=df.index)


def broj(x):
    try:
        return int(float(str(x).replace(".", "").replace(",", "."))) if str(x).strip() else None
    except ValueError:
        return None


def datum(x):
    for f in ("%d.%m.%Y", "%d.%m.%Y.", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(x).strip(), f).date().isoformat()
        except ValueError:
            continue
    return ""


def uvezi_vozila(putanja):
    df = citaj_csv(putanja)
    reg = stupac(df, "Registarski broj tablica", "Šifra artikla")
    reg = reg.where(reg != "", stupac(df, "Šifra artikla"))
    vin = stupac(df, "Broj šasije", "Broj šasije VIN", "Naziv artikla").str.upper().str.replace(" ", "")
    naziv = stupac(df, "Naziv automobila")
    marka = stupac(df, "Marka")
    km = stupac(df, "Broj kilometara")
    nova = osvjezena = 0
    for i in df.index:
        r, v = db.normaliziraj_registraciju(reg[i]), vin[i] if vin_ispravan(vin[i]) else ""
        if not r and not v:
            continue
        dijelovi = naziv[i].split(" ", 1)
        m = normaliziraj_marku(dijelovi[0]) if dijelovi[0] else normaliziraj_marku(marka[i].split(" ")[0] if marka[i] else "")
        model = dijelovi[1] if len(dijelovi) > 1 else ""
        postojece = db.nadji_vozilo(r, v)
        with db.connect() as c:
            if postojece:
                c.execute("""UPDATE vozilo SET vin=COALESCE(vin, ?), registracija=COALESCE(NULLIF(registracija,''), ?),
                             marka=COALESCE(NULLIF(marka,''), ?), model=COALESCE(NULLIF(model,''), ?), km_iz_programa=?
                             WHERE id=?""", (v or None, r or None, None if m == "NEPOZNATO" else m, model or None,
                                             broj(km[i]), postojece["id"]))
                osvjezena += 1
            else:
                if v and c.execute("SELECT 1 FROM vozilo WHERE vin=?", (v,)).fetchone():
                    continue
                c.execute("INSERT INTO vozilo (registracija, vin, marka, model, km_iz_programa) VALUES (?,?,?,?,?)",
                          (r or None, v or None, None if m == "NEPOZNATO" else m, model or None, broj(km[i])))
                nova += 1
    return {"vozila_nova": nova, "vozila_osvjezena": osvjezena}


def uvezi_stranke(putanje):
    putanje = [putanje] if isinstance(putanje, (str, Path)) else list(putanje)
    df = pd.concat([citaj_csv(p) for p in putanje], ignore_index=True).fillna("")   # stupci kojih nema u nekom izvozu
    if "Br.računa" in df.columns:          # isti račun može biti u više izvoza; broj se ponavlja svake godine,
        df = df[df["Br.računa"].astype(str).str.strip() != ""]          # pa je račun = broj + datum
        df = df.drop_duplicates([c for c in ("Br.računa", "Datum računa") if c in df.columns])
    d = pd.DataFrame({
        "partner": stupac(df, "Partner ID"), "kupac": stupac(df, "Kupac"), "oib": stupac(df, "OIB"),
        "telefon": stupac(df, "Telefon"), "email": stupac(df, "E-mail"),
        "reg": stupac(df, "Mj. troš.").map(db.normaliziraj_registraciju),
        "datum": stupac(df, "Datum računa").map(datum),
    })
    d = d[d.kupac != ""]
    # jedna stranka po Partner ID-u (ili po imenu kad ID nema); zadnji poznati telefon/e-mail
    d["kljuc"] = d.partner.where(d.partner != "", "IME:" + d.kupac.str.upper())
    d = d.sort_values("datum")
    stranke = {}
    novih = 0
    for kljuc, g in d.groupby("kljuc"):
        zadnji = lambda s: next((x for x in reversed(list(s)) if x), "")
        ime, tel, oib, mail = zadnji(g.kupac), zadnji(g.telefon), zadnji(g.oib), zadnji(g.email)
        tel_n = db.normaliziraj_telefon(tel) if tel else ""
        with db.connect() as c:
            s = c.execute("SELECT * FROM stranka WHERE partner_id=?", (kljuc,)).fetchone()
            if not s and tel_n:
                s = c.execute("SELECT * FROM stranka WHERE telefon=?", (tel_n,)).fetchone()
            if s:
                c.execute("""UPDATE stranka SET partner_id=COALESCE(partner_id, ?), oib=COALESCE(NULLIF(oib,''), ?),
                             email=COALESCE(NULLIF(email,''), ?) WHERE id=?""", (kljuc, oib or None, mail or None, s["id"]))
                sid = s["id"]
            else:
                zauzet = tel_n and c.execute("SELECT 1 FROM stranka WHERE telefon=?", (tel_n,)).fetchone()
                sid = c.execute("INSERT INTO stranka (ime_prezime, telefon, oib, email, partner_id) VALUES (?,?,?,?,?)",
                                (ime, None if (zauzet or not tel_n) else tel_n, oib or None, mail or None, kljuc)).lastrowid
                novih += 1
        stranke[kljuc] = sid
    # vozilo -> kupac s najnovijeg računa za tu registraciju
    povezano = 0
    s_reg = d[d.reg != ""].sort_values("datum").groupby("reg").tail(1)
    for _, r in s_reg.iterrows():
        v = db.nadji_vozilo(r.reg, "")
        if not v:
            v = {"id": db.dodaj_vozilo(None, {"registracija": r.reg})}
        db.azuriraj_stranku_vozila(v["id"], stranke[r.kljuc])
        povezano += 1
    return {"racuna_ukupno": len(d), "stranke_nove": novih, "stranki_ukupno": len(stranke),
            "vozila_povezana_sa_strankom": povezano, "racuna_bez_registracije": int((d.reg == "").sum())}


def uvezi_mjesta_troska(putanja):
    """Mjesto troška u programu = registracija vozila. Dodaje vozila kojih još nema."""
    df = citaj_csv(putanja)
    nova = 0
    for r in stupac(df, "Šifra").map(db.normaliziraj_registraciju):
        if len(r) >= 5 and not db.nadji_vozilo(r, ""):
            db.dodaj_vozilo(None, {"registracija": r})
            nova += 1
    return {"vozila_nova_iz_mjesta_troska": nova}


def kljuc_imena(ime):
    """'Horvat, Ana' i 'ANA HORVAT' daju isti ključ."""
    rijeci = re.sub(r"[^\wŠĐČĆŽšđčćž]+", " ", str(ime).upper()).split()
    return " ".join(sorted(rijeci))


def uvezi_klijente(putanja):
    df = citaj_csv(putanja)
    d = pd.DataFrame({
        "ime": stupac(df, "Prezime,ime/Naziv"), "sifra": stupac(df, "Šifra kupca"),
        "oib": stupac(df, "OIB"), "ulica": stupac(df, "Ulica"), "mjesto": stupac(df, "Poštanski br./Mjesto"),
        "reg": stupac(df, "Mjesto troška").map(db.normaliziraj_registraciju),
    })
    d = d[d.ime != ""]
    with db.connect() as c:
        sve = c.execute("SELECT id, ime_prezime, oib, partner_id FROM stranka").fetchall()
    po_oib = {s["oib"]: s["id"] for s in sve if s["oib"]}
    po_sifri = {s["partner_id"]: s["id"] for s in sve if s["partner_id"]}
    po_imenu = {}
    for s in sve:
        po_imenu.setdefault(kljuc_imena(s["ime_prezime"]), s["id"])
    nove = dopunjene = povezana = vec_ima_vlasnika = 0
    for _, r in d.iterrows():
        adresa = ", ".join(x for x in (r.ulica, r.mjesto) if x)
        sid = (po_oib.get(r.oib) if r.oib else None) or (po_sifri.get(r.sifra) if r.sifra else None) \
            or po_imenu.get(kljuc_imena(r.ime))
        with db.connect() as c:
            if sid:
                c.execute("""UPDATE stranka SET oib=COALESCE(NULLIF(oib,''), ?), adresa=COALESCE(NULLIF(adresa,''), ?)
                             WHERE id=?""", (r.oib or None, adresa or None, sid))
                dopunjene += 1
            else:
                sid = c.execute("INSERT INTO stranka (ime_prezime, oib, adresa, partner_id) VALUES (?,?,?,?)",
                                (r.ime, r.oib or None, adresa or None, r.sifra or None)).lastrowid
                nove += 1
        if r.oib:
            po_oib[r.oib] = sid
        po_imenu.setdefault(kljuc_imena(r.ime), sid)
        if len(r.reg) >= 5:
            v = db.nadji_vozilo(r.reg, "") or {"id": db.dodaj_vozilo(None, {"registracija": r.reg}), "stranka_id": None}
            if not v["stranka_id"]:
                db.azuriraj_stranku_vozila(v["id"], sid)
                povezana += 1
            elif v["stranka_id"] != sid:
                vec_ima_vlasnika += 1          # vlasnik s najnovijeg računa ima prednost
    return {"klijenti_novi": nove, "klijenti_dopunjeni": dopunjene, "vozila_povezana_iz_klijenata": povezana,
            "klijenti_vozilo_vec_ima_drugog_vlasnika": vec_ima_vlasnika}


def uvezi_otpremnice(mapa_otpremnica):
    """CSV otpremnice dobavljača (stupci E-Šifra, E-Naziv) u katalog dijelova. Cijene se NE uvoze.
    Broj dokumenta je naziv datoteke; dobavljač je slovni prefiks naziva (npr. HRSSHL)."""
    with db.connect() as c:
        prije = c.execute("SELECT COUNT(*) n FROM dio_katalog").fetchone()["n"]
    redaka = datoteka = 0
    for p in sorted(x for x in mapa_otpremnica.iterdir() if x.suffix.lower() == ".csv"):   # Windows: *.csv i *.CSV su iste
        df = citaj_csv(p)
        if "E-Šifra" not in df.columns:
            continue
        dobavljac = re.match(r"[A-Za-z]*", p.stem).group(0) or "otpremnica"
        redaka += db.uvezi_otpremnicu(df.to_dict("records"), "E-Šifra", "E-Naziv", dobavljac, None, p.stem)
        datoteka += 1
    with db.connect() as c:
        poslije = c.execute("SELECT COUNT(*) n FROM dio_katalog").fetchone()["n"]
    return {"otpremnica_datoteka": datoteka, "otpremnica_redaka": redaka, "dijelova_novih_u_katalogu": poslije - prije}


def datoteke_racuna(mapa):
    """Svi izvozi računa u mapi (prepoznaju se po stupcu 'Br.računa')."""
    nadjene = []
    for p in sorted(x for x in mapa.iterdir() if x.suffix.lower() == ".csv"):
        try:
            if "Br.računa" in citaj_csv(p).columns:
                nadjene.append(p)
        except Exception:
            continue
    return nadjene


def main(mapa, povijest_csv=None):
    """povijest_csv: račun-povijest za uvoz; ako nije zadano, data/raw/povijest_iz_racuna.csv (iz priprema_racuna.py)."""
    mapa = Path(mapa)
    db.init_db()
    rez = {}
    for ime in ("vozila_CsvExportFile.CSV", "VIN,km, vozila.csv"):
        if (mapa / ime).exists():
            rez.update(uvezi_vozila(mapa / ime))
            break
    kandidati = [Path(povijest_csv)] if povijest_csv else [ROOT / "data/raw/povijest_iz_racuna.csv", mapa / "povijest_iz_racuna.csv"]
    povijest = next((p for p in kandidati if p.exists()), None)
    if povijest:
        import uvezi_povijest
        rez.update(uvezi_povijest.uvezi(povijest, tiho=True))
    if (mapa / "mjesta troska CsvExportFile.CSV").exists():
        rez.update(uvezi_mjesta_troska(mapa / "mjesta troska CsvExportFile.CSV"))
    racuni = datoteke_racuna(mapa)
    if racuni:
        rez["datoteka_racuna"] = len(racuni)
        rez.update(uvezi_stranke(racuni))
    if (mapa / "klijenti vlasnici vozila CsvExportFile.CSV").exists():
        rez.update(uvezi_klijente(mapa / "klijenti vlasnici vozila CsvExportFile.CSV"))
    if (mapa / "OTPREMNICE").is_dir():
        rez.update(uvezi_otpremnice(mapa / "OTPREMNICE"))
    with db.connect() as c:
        rez["u_bazi_vozila"] = c.execute("SELECT COUNT(*) n FROM vozilo").fetchone()["n"]
        rez["u_bazi_vozila_s_vlasnikom"] = c.execute("SELECT COUNT(*) n FROM vozilo WHERE stranka_id IS NOT NULL").fetchone()["n"]
        rez["u_bazi_stranaka"] = c.execute("SELECT COUNT(*) n FROM stranka").fetchone()["n"]
        rez["u_bazi_stranaka_s_telefonom"] = c.execute("SELECT COUNT(*) n FROM stranka WHERE telefon IS NOT NULL").fetchone()["n"]
        rez["u_bazi_vozila_s_poviješću"] = c.execute("SELECT COUNT(DISTINCT vozilo_id) n FROM nalog").fetchone()["n"]
    for k, v in rez.items():
        print(f"{k}: {v}")
    return rez


if __name__ == "__main__":
    main(sys.argv[1])
