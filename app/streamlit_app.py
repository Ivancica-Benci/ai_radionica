"""Radionica: sve na jednom ekranu, po karticama.

Vlasnik / administrator: Kalendar · Novi termin · Unos odrađenog posla · Radionica (rad na vozilu) ·
                         Dijelovi i otpremnice · Povijest vozila · Obavijesti · Korisnici
Mehaničar:               Radionica (VIN -> kilometri -> radovi -> završetak) · Povijest vozila

Pokretanje (računalo u radionici):   streamlit run app/streamlit_app.py --server.address 0.0.0.0
Mobiteli (isti Wi-Fi) otvaraju:      http://<IP računala>:8501

NAPOMENA: prijava je jednostavna (korisnik + PIN) i služi za demonstraciju uloga.
"""
import io
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "app"))

import db
from km_citac import citaj_km, provjeri_km
from vin_citac import sirovi_nizovi, uskladi_s_terminima
try:
    import predvidi
    from ml_znacajke import normaliziraj_marku
except Exception:      # modeli nisu učeni ili nedostaje biblioteka
    predvidi = None

st.set_page_config(page_title="Radionica", layout="wide")
db.init_db()
if "km_ocisceno" not in st.session_state:      # jednom po sesiji: slike km starije od 30 dana se brišu
    db.ocisti_slike_km(30)
    st.session_state["km_ocisceno"] = True


def ocr_nad_slikom(slika_file, funkcija):
    """OCR čita s diska: slika se privremeno spremi, pročita i ODMAH obriše (ne ostaje original od 3-4 MB)."""
    with tempfile.NamedTemporaryFile(suffix=Path(slika_file.name).suffix, delete=False) as f:
        f.write(slika_file.getvalue())
    try:
        return funkcija(f.name)
    finally:
        Path(f.name).unlink(missing_ok=True)


STATUS = {"zakazan": "zakazan", "u_radu": "u radu", "zatvoren": "zatvoren"}


def hr_datum(tekst):
    """'2026-11-29...' -> '29.11.2026.'"""
    t = (tekst or "")[:10]
    return f"{t[8:10]}.{t[5:7]}.{t[:4]}." if len(t) == 10 else "—"


def opis_vozila(v):
    return f"{v['marka'] or ''} {v['model'] or ''} ({v['registracija'] or v['vin'] or 'bez oznake'})".strip()


def ponuda_dijelova():
    """Padajući izbornik dijelova: prvo katalog (otpremnice, ručni unos), zatim grupe iz šifrarnika."""
    opcije = [None]
    for d in db.katalog_dijelova():
        opcije.append({"katalog_id": d["id"], "sifra": d["sifra"] or "", "naziv": d["naziv"] or "",
                       "grupa": d["grupa"] or "", "oznaka": f"{d['sifra'] or ''} · {d['naziv'] or ''}"
                                                           + (f" ({d['dobavljac']})" if d["dobavljac"] else "")})
    for g in db.sifrarnik_dijelova():
        opcije.append({"katalog_id": None, "sifra": "", "naziv": "", "grupa": g["grupa"],
                       "oznaka": f"grupa: {g['grupa']}"})
    return opcije


# ------------------------------------------------------------------ prijava
korisnici = db.korisnici()
if not korisnici:
    st.title("Prvo pokretanje")
    ime = st.text_input("Ime vlasnika")
    pin = st.text_input("PIN", type="password")
    if st.button("Napravi vlasnika") and ime:
        db.dodaj_korisnika(ime, "vlasnik", pin)
        st.rerun()
    st.stop()

with st.sidebar:
    izbor = st.selectbox("Korisnik", korisnici, format_func=lambda k: f"{k['ime']} ({k['uloga']})")
    pin = st.text_input("PIN", type="password")
if izbor["pin"] and pin != izbor["pin"]:
    st.warning("Upiši PIN u bočnoj traci.")
    st.stop()
uloga, KID = izbor["uloga"], izbor["id"]


# ------------------------------------------------------------------ zajedničko: stranka i vozilo
def odabir_vozila(prefiks: str):
    """Pretraga po telefonu, imenu i prezimenu, registraciji ili VIN-u -> postojeće vozilo,
    novo vozilo postojeće stranke ili nova stranka. Vraća id vozila ili None dok podaci nisu potpuni."""
    upit = st.text_input("🔎 Traži: telefon, ime i prezime, registracija ili VIN", key=f"{prefiks}_upit",
                         placeholder="npr. 091 234 5678, Horvat, PŽ123AB")
    if not upit.strip():
        st.caption("Upiši bilo koji podatak o stranci ili vozilu. Za novu stranku upiši njezin telefon.")
        return None
    vozila = db.trazi_vozila(upit)
    stranke = db.trazi_stranke(upit)
    NOVA = ("nova", None)
    opcije = [("vozilo", v) for v in vozila] + [("novo", s) for s in stranke] + [NOVA]

    def oznaka(o):
        vrsta, x = o
        if vrsta == "vozilo":
            return f"🚗 {x['registracija'] or 'bez reg.'} · {x['marka'] or ''} {x['model'] or ''} · {x['ime_prezime'] or 'bez vlasnika'} · {x['telefon'] or ''}"
        if vrsta == "novo":
            return f"➕ Novo vozilo za: {x['ime_prezime']} · {x['telefon'] or ''}"
        return "➕ Nova stranka"
    if not vozila and not stranke:
        st.info("Nije pronađeno ništa. Upiši podatke nove stranke.")
    izbor_i = st.radio("Rezultati", range(len(opcije)), format_func=lambda i: oznaka(opcije[i]), key=f"{prefiks}_rez_{upit}")
    vrsta, x = opcije[izbor_i]
    if vrsta == "vozilo":
        if not x["stranka_id"]:
            st.warning("Vozilo nema upisanog vlasnika (npr. uvezeno iz starih računa). Poveži ga sa strankom:")
            if st.toggle("Poveži sa strankom", key=f"{prefiks}_povezi_{x['id']}"):
                s = odabir_stranke(prefiks + "_pov")
                if s and st.button("Poveži", key=f"{prefiks}_povezi_btn"):
                    db.azuriraj_stranku_vozila(x["id"], s["id"])
                    st.rerun()
        obrazac_podataka(x, prefiks)
        return x["id"]
    if vrsta == "novo":
        stranka = x
    else:
        stranka = odabir_stranke(prefiks, upit)
        if not stranka:
            return None
    st.success(f"Stranka: {stranka['ime_prezime']}")

    kljuc_novo = f"{prefiks}_novo_vozilo_id"
    if st.session_state.get(kljuc_novo):
        return st.session_state[kljuc_novo]
    with st.container(border=True):
        st.markdown("**Novo vozilo**: slikaj stranu dozvole s podacima o vozilu ili upiši ručno.")
        d1, d2 = st.columns(2)
        slika = d1.file_uploader("Dozvola: strana s podacima o vozilu (čita se automatski)", type=["jpg", "jpeg", "png"],
                                 key=f"{prefiks}_dozvola")
        prednja = d2.file_uploader("Dozvola: prednja strana (samo se sprema)", type=["jpg", "jpeg", "png"],
                                   key=f"{prefiks}_dozvola_prednja")
        podaci = {k: "" for k in ["vin", "marka", "model", "tip_model", "gorivo", "snaga_kw", "obujam_cm3", "datum_b"]}
        if slika:
            kljuc_ocr = f"{prefiks}_ocr_{slika.file_id}"
            if kljuc_ocr not in st.session_state:
                with st.spinner("Čitam dozvolu..."):
                    from ocr_po_poljima import ekstrahiraj
                    st.session_state[kljuc_ocr] = ocr_nad_slikom(slika, ekstrahiraj)
            podaci.update(st.session_state[kljuc_ocr])
            st.caption("Pročitano s dozvole. Provjeri i ispravi prije spremanja.")
        nazivi = {"registracija": "Registracija", "vin": "VIN (E)", "marka": "Marka (D.1)", "model": "Model (D.3)",
                  "tip_model": "Tip (14)", "gorivo": "Gorivo (P.3)", "snaga_kw": "Snaga kW (P.2)",
                  "obujam_cm3": "Obujam cm³ (P.1)", "datum_b": "Prva registracija (B)"}
        potvrda, stupci = {}, st.columns(3)
        for i, (k, naziv) in enumerate(nazivi.items()):
            potvrda[k] = stupci[i % 3].text_input(naziv, value=str(podaci.get(k, "")),
                                                   key=f"{prefiks}_{k}_{slika.file_id if slika else 'r'}")
        if st.button("Spremi vozilo", key=f"{prefiks}_spremi_voz", disabled=not (potvrda["registracija"] or potvrda["vin"])):
            vid = db.dodaj_vozilo(stranka["id"], potvrda)
            if db.vozilo(vid)["stranka_id"] != stranka["id"]:
                db.azuriraj_stranku_vozila(vid, stranka["id"])
                st.info("Vozilo s tim VIN-om već postoji u bazi; povezano je s ovom strankom.")
            for f, strana in ((slika, "podaci"), (prednja, "prednja")):
                if f:
                    db.spremi_dozvolu(vid, stranka["id"], Image.open(f), strana)
            st.session_state[kljuc_novo] = vid
            st.rerun()
    return None


def tocke(n):
    return f"{n:,}".replace(",", ".")


def obrazac_podataka(v, prefiks):
    """Popunjeni obrazac: sve što već znamo o vozilu i vlasniku (uvezeno iz programa i starih računa).
    Prazna polja (npr. telefon) mogu se dopuniti i spremiti odmah."""
    s = db.stranka(v["stranka_id"]) if v["stranka_id"] else None
    zadnji = db.zadnji_posjet(v["id"])
    with st.container(border=True):
        st.markdown(f"**Podaci koje imamo** · {opis_vozila(v)}")
        info = []
        if zadnji:
            info.append(f"zadnji posjet {hr_datum(zadnji['planirani_datum'])}"
                        + (f" na {tocke(zadnji['km'])} km" if zadnji["km"] else ""))
        if v.get("km_iz_programa"):
            info.append(f"km iz programa: {tocke(v['km_iz_programa'])}")
        if v.get("vin"):
            info.append(f"VIN {v['vin']}")
        if info:
            st.caption(" · ".join(info))
        if not s:
            return
        nazivi = {"ime_prezime": "Ime i prezime / naziv", "telefon": "Telefon", "email": "E-mail",
                  "oib": "OIB", "adresa": "Adresa"}
        stupci = st.columns(3)
        nove = {k: stupci[i % 3].text_input(n, value=s.get(k) or "", key=f"{prefiks}_s_{k}_{s['id']}")
                for i, (k, n) in enumerate(nazivi.items())}
        promjene = {k: x for k, x in nove.items() if x.strip() != (s.get(k) or "")}
        if not s.get("telefon"):
            st.caption("Telefon nedostaje: upiši ga i spremi, pa će se stranka idući put naći i po broju.")
        if promjene and st.button("Spremi podatke stranke", key=f"{prefiks}_spremi_s_{s['id']}"):
            try:
                db.azuriraj_stranku(s["id"], promjene)
                st.success("Podaci stranke spremljeni.")
                st.rerun()
            except ValueError as e:
                st.error(str(e))


def odabir_stranke(prefiks: str, upit: str = ""):
    """Upis nove stranke (telefon + ime). Vraća stranku kad je spremljena."""
    c1, c2 = st.columns(2)
    zadani_tel = upit if any(ch.isdigit() for ch in upit) else ""
    telefon = c1.text_input("Telefon nove stranke", value=zadani_tel, key=f"{prefiks}_ntel")
    ime = c2.text_input("Ime i prezime", value="" if zadani_tel else upit, key=f"{prefiks}_nime")
    postojeca = db.nadji_stranku(telefon) if telefon else None
    if postojeca:
        st.info(f"Taj broj već ima stranka {postojeca['ime_prezime']}.")
        return postojeca
    kljuc = f"{prefiks}_nova_stranka_id"
    if st.session_state.get(kljuc):
        return db.stranka(st.session_state[kljuc])
    if st.button("Spremi stranku", key=f"{prefiks}_spremi_stranku", disabled=not (telefon and ime)):
        st.session_state[kljuc] = db.dodaj_stranku(ime, telefon)
        st.rerun()
    return None


def odabir_radova(prefiks: str):
    """Paket + vrste radova iz šifrarnika + detalji za svaki rad. Vraća listu radova za bazu."""
    sif = db.sifrarnik()
    paketi = db.paketi()
    paket = st.selectbox("Brzi odabir paketa", ["—"] + list(paketi), key=f"{prefiks}_paket")
    zadano = [x for x in sif if x["sifra"] in paketi.get(paket, [])]
    odabrani = st.multiselect("Radovi", sif, default=zadano, key=f"{prefiks}_radovi_{paket}",
                              format_func=lambda s: f"{s['sustav']} · {s['naziv']}", placeholder="Odaberi radove")
    radovi = []
    for s in odabrani:
        detalj = st.text_input(f"Što točno: {s['naziv']}", placeholder="npr. filter kabine, ulje 5W-30",
                               key=f"{prefiks}_det_{s['id']}")
        radovi.append({"sifrarnik_id": s["id"], "sifra": s["sifra"], "naziv": s["naziv"], "parametri": detalj})
    dodatni = st.text_input("Rad koji nije u popisu (neobavezno)", key=f"{prefiks}_dodatni")
    if dodatni:
        radovi.append({"naziv": dodatni, "parametri": ""})
    return radovi


def prijedlog_dijelova(vozilo_id, mjesec, radovi):
    if not (radovi and predvidi is not None and predvidi.modeli_dostupni()):
        return
    v = db.vozilo(vozilo_id)
    zkm, _ = db.zadnji_km(vozilo_id)
    sifre = [r["sifra"] for r in radovi if r.get("sifra")]
    marka = normaliziraj_marku(v["marka"])
    prijedlog = predvidi.predlozi_dijelove(marka, zkm / 1000 if zkm else None, mjesec, sifre)
    sati = predvidi.predlozi_sate(marka, zkm / 1000 if zkm else None, mjesec, sifre)
    with st.container(border=True):
        st.markdown("**Prijedlog modela** (naučen na starim računima; provjeri prije naručivanja)")
        for _, naziv, p_ in prijedlog:
            st.write(f"{'🟢' if p_ >= 0.6 else '🟡' if p_ >= 0.35 else '⚪'} {naziv} · {int(p_ * 100)} %")
        if sati:
            st.caption(f"Orijentacijski naplaćeni sati: {sati:g} h")


# ------------------------------------------------------------------ vlasnik: kalendar
def kartica_kalendar():
    c1, c2 = st.columns([2, 3])
    raspon = c1.radio("Prikaz", ["Danas", "Sutra", "Ovaj tjedan", "Zadnjih 7 dana", "Odaberi"], horizontal=True)
    danas = date.today()
    od, do = {"Danas": (danas, danas), "Sutra": (danas + timedelta(1), danas + timedelta(1)),
              "Ovaj tjedan": (danas - timedelta(danas.weekday()), danas + timedelta(6 - danas.weekday())),
              "Zadnjih 7 dana": (danas - timedelta(7), danas)}.get(raspon, (None, None))
    if raspon == "Odaberi":
        izbor_datuma = c2.date_input("Razdoblje", value=(danas, danas + timedelta(7)))
        od, do = (izbor_datuma + (izbor_datuma[0],))[:2] if isinstance(izbor_datuma, tuple) else (izbor_datuma, izbor_datuma)
    nalozi = db.nalozi_u_razdoblju(str(od), str(do))
    if not nalozi:
        st.info("Nema naloga u tom razdoblju. Novi termin dodaješ na kartici \"Novi termin\".")
    znak = {"zakazan": "🕓", "u_radu": "🔧", "zatvoren": "✅"}
    for dan in sorted({n["planirani_datum"] for n in nalozi}):
        d = date.fromisoformat(dan)
        st.subheader(f"{['Ponedjeljak', 'Utorak', 'Srijeda', 'Četvrtak', 'Petak', 'Subota', 'Nedjelja'][d.weekday()]}, {d:%d.%m.%Y.}")
        for n in [x for x in nalozi if x["planirani_datum"] == dan]:
            with st.expander(f"{znak.get(n['status'], '')} #{n['id']} {opis_vozila(n)} · {n['ime_prezime'] or ''}"
                             f" · mehaničar: {n['mehanicar'] or '—'}"):
                if n["napomena_vlasnika"]:
                    st.write("Napomena:", n["napomena_vlasnika"])
                for r in db.radovi_naloga(n["id"]):
                    st.caption(f"{'✅' if r['odradjen'] else '▫️'} {r['naziv']} {r['parametri'] or ''}")
                if n["status"] == "zatvoren" and uloga == "vlasnik":
                    if st.button("Ponovno otvori nalog", key=f"reopen_{n['id']}"):
                        db.ponovno_otvori(n["id"], KID)
                        st.rerun()


# ------------------------------------------------------------------ vlasnik: novi termin
def kartica_termin():
    st.markdown("Zakazivanje vozila za bilo koji dan (danas, sutra, sljedeći tjedan).")
    vozilo_id = odabir_vozila("t")
    if not vozilo_id:
        return
    st.divider()
    c1, c2 = st.columns(2)
    datum = c1.date_input("Datum dolaska", value=date.today() + timedelta(1), min_value=date.today(), key="t_datum")
    meh = c2.selectbox("Mehaničar", [None] + [k for k in db.korisnici() if k["uloga"] in ("mehanicar", "vlasnik")],
                       format_func=lambda k: "— odredit ću kasnije —" if k is None else k["ime"], key="t_meh")
    radovi = odabir_radova("t")
    prijedlog_dijelova(vozilo_id, datum.month, radovi)
    napomena = st.text_area("Napomena za mehaničara", key="t_napomena")
    if st.button("Zakaži termin", type="primary", disabled=not radovi):
        nid = db.zakazi_nalog(vozilo_id, str(datum), radovi, napomena, KID, meh["id"] if meh else None)
        st.success(f"Zakazan nalog br. {nid} za {datum:%d.%m.%Y.}")
        st.session_state.pop("t_novo_vozilo_id", None)


# ------------------------------------------------------------------ vlasnik: unos odrađenog posla
def kartica_unatrag():
    st.markdown("Upis posla koji je **već odrađen** (npr. prije par dana). Sprema se kao zatvoren nalog u povijest vozila.")
    vozilo_id = odabir_vozila("u")
    if not vozilo_id:
        return
    st.divider()
    c1, c2, c3 = st.columns(3)
    datum = c1.date_input("Datum rada", value=date.today(), max_value=date.today(), key="u_datum")
    zkm, _ = db.zadnji_km(vozilo_id)
    km = c2.number_input("Kilometri", min_value=0, step=1, value=0, key="u_km")
    sati = c3.number_input("Radnih sati", min_value=0.0, step=0.25, key="u_sati")
    if km:
        status, poruka = provjeri_km(int(km), zkm)
        {"ok": st.info, "upozorenje": st.warning, "greska": st.warning}[status](poruka)
    radovi = odabir_radova("u")
    for r in radovi:
        r["parametri"] = r.get("parametri", "")
    dijelovi = st.multiselect("Ugrađeni dijelovi", ponuda_dijelova()[1:], key="u_dijelovi",
                              format_func=lambda d: d["oznaka"], placeholder="Odaberi dijelove (neobavezno)")
    napomena = st.text_area("Napomena", key="u_napomena")
    if st.button("Spremi odrađeni posao", type="primary", disabled=not radovi):
        nid = db.unesi_odradjeni_nalog(vozilo_id, str(datum), int(km) if km else None, radovi,
                                       [{"naziv": d["naziv"] or d["grupa"], "sifra": d["sifra"], "grupa": d["grupa"],
                                         "katalog_id": d["katalog_id"]} for d in dijelovi],
                                       sati, KID, napomena)
        st.success(f"Spremljeno kao zatvoren nalog br. {nid}. Vidi se u povijesti vozila.")
        st.session_state.pop("u_novo_vozilo_id", None)


# ------------------------------------------------------------------ radionica (mehaničar i vlasnik)
def kartica_radionica():
    danas = str(date.today())
    nalozi = db.nalozi_za_dan(danas, KID if uloga == "mehanicar" else None)
    if not nalozi:
        st.info("Danas nema zakazanih vozila.")
        return
    ids = [n["id"] for n in nalozi]
    if st.session_state.get("r_nalog") not in ids:
        st.session_state["r_nalog"] = ids[0]
    nid = st.selectbox("Vozilo", ids, key="r_nalog",
                       format_func=lambda i: (lambda n: f"#{n['id']} {opis_vozila(n)} · {STATUS.get(n['status'], n['status'])}")(
                           next(x for x in nalozi if x["id"] == i)))
    n = next(x for x in nalozi if x["id"] == nid)
    vid = n["vozilo_id"]
    if n["napomena_vlasnika"]:
        st.info(f"Napomena vlasnika: {n['napomena_vlasnika']}")

    t_vin, t_km, t_rad, t_kraj = st.tabs(["1 · VIN", "2 · Kilometri", "3 · Radovi", "4 · Završetak"],
                                         key="r_kartica", on_change="rerun")
    if t_vin.open:
        with t_vin:
            st.caption("Slikaj VIN na vozilu (pločica ili vjetrobran). Aplikacija ga usporedi s danas zakazanim vozilima.")
            vin_slika = st.file_uploader("Fotografija VIN-a", type=["jpg", "jpeg", "png"], key="r_vin_foto")
            if vin_slika:
                vini = [x["vin"] for x in nalozi if x["vin"]]
                vin, sl, _ = uskladi_s_terminima(ocr_nad_slikom(vin_slika, sirovi_nizovi), vini)
                if vin:
                    pogodak = next(x for x in nalozi if x["vin"] == vin)
                    st.success(f"Prepoznato: {opis_vozila(pogodak)} (sličnost {sl}).")
                    if pogodak["id"] != nid and st.button("Odaberi ovo vozilo"):
                        st.session_state["r_nalog"] = pogodak["id"]
                        st.rerun()
                else:
                    st.warning("VIN nije prepoznat. Odaberi vozilo ručno na vrhu.")
            else:
                st.write(f"VIN odabranog vozila: `{n['vin'] or 'nije upisan'}`")

    if t_km.open:
        with t_km:
            if n["status"] != "zakazan":
                st.success(f"Rad je započet, kilometri: {n['km']}")
            else:
                km_slika = st.file_uploader("Fotografija kilometar-sata", type=["jpg", "jpeg", "png"], key="r_km_foto")
                prijedlog = 0
                if km_slika:
                    kljuc = f"r_km_{km_slika.file_id}"
                    if kljuc not in st.session_state:
                        with st.spinner("Čitam kilometre..."):
                            st.session_state[kljuc] = ocr_nad_slikom(km_slika, citaj_km)
                    km, pouzd, _ = st.session_state[kljuc]
                    prijedlog = km or 0
                    st.caption(f"Pročitano: {km} (pouzdanost {pouzd}). Provjeri i ispravi!")
                km_unos = st.number_input("Kilometri", min_value=0, step=1, value=int(prijedlog), key=f"r_km_unos_{prijedlog}")
                zkm, _ = db.zadnji_km(vid)
                status, poruka = provjeri_km(int(km_unos), zkm)
                {"ok": st.info, "upozorenje": st.warning, "greska": st.error}[status](poruka)
                if st.button("Započni rad", type="primary", disabled=status == "greska" or km_unos == 0):
                    if km_slika:
                        db.spremi_sliku(nid, vid, "km", Image.open(km_slika))
                    db.otvori_nalog(nid, KID, int(km_unos))
                    st.session_state["r_kartica"] = "3 · Radovi"
                    st.rerun()

    if t_rad.open:
        with t_rad:
            if n["status"] == "zakazan":
                st.warning("Prvo upiši kilometre na kartici 2 (time počinje rad).")
                return
            ponuda = ponuda_dijelova()
            for r in db.radovi_naloga(nid):
                with st.expander(f"{'✅' if r['odradjen'] else '▫️'} {r['naziv']}  {('· ' + r['parametri']) if r['parametri'] else ''}"):
                    if r["planiran"]:
                        st.caption(f"Vlasnik je upisao: {r['parametri'] or '—'}")
                    ok = st.checkbox("Odrađeno", value=bool(r["odradjen"]), key=f"r_ok_{r['id']}")
                    if ok != bool(r["odradjen"]):
                        db.oznaci_rad(r["id"], ok)
                        st.rerun()
                    nap = st.text_area("Napomena mehaničara", value=r.get("napomena_mehanicara") or "",
                                       key=f"r_nap_{r['id']}", placeholder="npr. ulje 4,8 L 5W-30, diskovi istrošeni")
                    if nap != (r.get("napomena_mehanicara") or ""):
                        db.spremi_napomenu_rada(r["id"], nap)
                    c1, c2, c3 = st.columns([4, 1, 1])
                    dio = c1.selectbox("Dio", ponuda, key=f"r_dio_{r['id']}",
                                       format_func=lambda d: "— odaberi dio —" if d is None else d["oznaka"])
                    kol = c2.number_input("Kol.", min_value=0.0, value=1.0, step=1.0, key=f"r_kol_{r['id']}")
                    if c3.button("Dodaj", key=f"r_dodaj_{r['id']}", disabled=dio is None):
                        db.dodaj_dio(nid, KID, dio["naziv"] or dio["grupa"], dio["sifra"], kol, "", "ugradjeno",
                                     dio["grupa"], rad_id=r["id"], katalog_id=dio["katalog_id"])
                        st.rerun()
                    for d in db.dijelovi_rada(r["id"]):
                        st.caption(f"🔩 {d['sifra'] or ''} {d['naziv'] or ''} × {d['kolicina']:g}")
                    foto = st.file_uploader("Slika uz ovaj rad", type=["jpg", "jpeg", "png"], key=f"r_foto_{r['id']}")
                    if foto and st.button("Spremi sliku", key=f"r_sfoto_{r['id']}"):
                        db.spremi_sliku(nid, vid, "rad", Image.open(foto), rad_id=r["id"])
                        st.rerun()
                    slike = [s["putanja"] for s in db.slike_rada(r["id"]) if Path(s["putanja"]).exists()]
                    if slike:
                        st.image(slike, width=160)
            with st.expander("➕ Rad koji nije bio na planu"):
                novi = st.text_input("Naziv rada", key="r_novi_rad")
                novi_par = st.text_input("Detalji", key="r_novi_par")
                if st.button("Dodaj rad", disabled=not novi):
                    db.dodaj_rad(nid, KID, novi, novi_par)
                    st.rerun()

    if t_kraj.open:
        with t_kraj:
            if n["status"] == "zakazan":
                st.warning("Rad još nije započet.")
                return
            nap = st.text_area("Napomena za vlasnika", placeholder="npr. potrebna zamjena prednjih diskova", key="r_kraj_nap")
            za_stranku = st.checkbox("Stranku treba obavijestiti", key="r_kraj_str")
            if st.button("Spremi napomenu", disabled=not nap):
                db.dodaj_napomenu(nid, KID, nap, za_stranku)
                st.success("Spremljeno.")
            sati = st.number_input("Stvarno radnih sati", min_value=0.0, step=0.25, key="r_kraj_sati")
            if st.button("Zatvori nalog", type="primary"):
                try:
                    db.zatvori_nalog(nid, KID, sati)
                    st.success("Nalog zatvoren.")
                    st.session_state["r_kartica"] = "1 · VIN"
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))


# ------------------------------------------------------------------ dijelovi i otpremnice
def kartica_dijelovi():
    st.markdown("Dijelovi upisani ovdje pojavljuju se mehaničaru u padajućem izborniku. "
                "Iz otpremnice se uzimaju samo **šifra, naziv i grupa**; cijene i podaci kupca se ne čitaju.")
    c1, c2 = st.columns(2)
    with c1.container(border=True):
        st.markdown("**Uvoz otpremnice (CSV)**")
        f = st.file_uploader("CSV datoteka od dobavljača", type=["csv"], key="o_csv")
        if f:
            sirovo = f.getvalue()
            try:
                df = pd.read_csv(io.BytesIO(sirovo), sep=None, engine="python", encoding="utf-8-sig", dtype=str)
            except UnicodeDecodeError:
                df = pd.read_csv(io.BytesIO(sirovo), sep=None, engine="python", encoding="cp1250", dtype=str)
            df = df.fillna("")
            stupci = list(df.columns)
            s_sifra = st.selectbox("Stupac sa šifrom dijela", stupci, key="o_s_sifra")
            s_naziv = st.selectbox("Stupac s nazivom", stupci, index=min(1, len(stupci) - 1), key="o_s_naziv")
            s_grupa = st.selectbox("Stupac s grupom (neobavezno)", [None] + stupci, key="o_s_grupa")
            dobavljac = st.text_input("Dobavljač", key="o_dob")
            st.dataframe(df[[c for c in {s_sifra, s_naziv} if c]].head(5), hide_index=True)
            if st.button("Uvezi dijelove", type="primary"):
                n = db.uvezi_otpremnicu(df.to_dict("records"), s_sifra, s_naziv, dobavljac, s_grupa, f.name)
                st.success(f"Uvezeno ili osvježeno dijelova: {n}")
        st.caption("PDF otpremnice: dolazi kad dobijemo primjer otpremnice dobavljača.")
    with c2.container(border=True):
        st.markdown("**Ručni unos dijela**")
        sifra = st.text_input("Šifra", key="o_sifra")
        naziv = st.text_input("Naziv", key="o_naziv", placeholder="npr. Filter ulja MANN W 712/95")
        grupa = st.selectbox("Grupa", [""] + [g["grupa"] for g in db.sifrarnik_dijelova()], key="o_grupa",
                             format_func=lambda g: g or "— bez grupe —")
        dob = st.text_input("Dobavljač", key="o_dob2")
        if st.button("Dodaj u katalog", disabled=not (sifra or naziv)):
            db.dodaj_u_katalog(sifra, naziv, grupa, dob)
            st.success("Dodano.")
    upit = st.text_input("🔎 Traži u katalogu (šifra, naziv, grupa)", key="o_upit")
    kat = db.katalog_dijelova(upit)
    if kat:
        st.dataframe(pd.DataFrame(kat)[["sifra", "naziv", "grupa", "dobavljac", "izvor"]], hide_index=True,
                     use_container_width=True)
    else:
        st.caption("Katalog je prazan.")


# ------------------------------------------------------------------ povijest, obavijesti, korisnici
def kartica_povijest():
    upit = st.text_input("🔎 Registracija, VIN, telefon ili ime i prezime", key="p_upit").strip()
    if not upit:
        return
    nadjena = db.trazi_vozila(upit)
    if not nadjena:
        st.info("Nije pronađeno nijedno vozilo.")
    for v in nadjena:
        st.subheader(f"{v['marka'] or ''} {v['model'] or ''} · {v['registracija'] or ''}")
        st.caption(f"VIN {v['vin'] or '—'} · {v['gorivo'] or '—'} · {v['snaga_kw'] or '—'} kW · "
                   f"{v['obujam_cm3'] or '—'} cm³ · vlasnik: {v['ime_prezime'] or '—'} {v['telefon'] or ''}"
                   + (f" · km u starom programu: {v['km_iz_programa']}" if v.get("km_iz_programa") else ""))
        if uloga in ("vlasnik", "administrator"):
            with st.expander(f"🪪 Prometne dozvole ({len(db.dozvole_vozila(v['id']))}) · samo interno"):
                for dz in db.dozvole_vozila(v["id"]):
                    if Path(dz["putanja"]).exists():
                        st.image(dz["putanja"], width=320, caption=f"{hr_datum(dz['nastala'])} · "
                                 f"{'podaci o vozilu' if dz['vrsta'] == 'dozvola_podaci' else 'prednja strana'} · "
                                 f"vlasnik: {dz['ime_prezime'] or '—'}")
                st.caption("Nova dozvola (npr. promjena vlasnika). Stare ostaju spremljene.")
                c1, c2 = st.columns(2)
                nova = c1.file_uploader("Fotografija", type=["jpg", "jpeg", "png"], key=f"p_dz_{v['id']}")
                strana = c2.radio("Strana", ["podaci", "prednja"], horizontal=True, key=f"p_dz_str_{v['id']}",
                                  format_func=lambda x: "podaci o vozilu" if x == "podaci" else "prednja strana")
                if nova and c2.button("Spremi dozvolu", key=f"p_dz_btn_{v['id']}"):
                    db.spremi_dozvolu(v["id"], v["stranka_id"], Image.open(nova), strana)
                    st.rerun()
        for n in db.povijest_vozila(v["id"]):
            with st.expander(f"{hr_datum(n['zatvoren_ts'] or n['planirani_datum'])} · {n['km'] or '—'} km · {STATUS.get(n['status'], n['status'])}"):
                st.write(f"Mehaničar: {n['mehanicar'] or '—'} · stvarni sati: {n['stvarni_sati'] or '—'} · "
                         f"naplaćeni: {n['naplaceni_sati'] or '—'} · izvor: {n['izvor']}")
                if n["napomena_vlasnika"]:
                    st.warning(n["napomena_vlasnika"])
                for r in n["radovi"]:
                    st.write(f"- {r['naziv']} {r['parametri'] or ''}"
                             + (f" — {r['napomena_mehanicara']}" if r.get("napomena_mehanicara") else ""))
                for d in n["dijelovi"]:
                    st.caption(f"dio: {d['grupa'] or ''} {d['naziv'] or ''} {d['sifra'] or ''} ({d['status']})")
                slike = [s["putanja"] for s in n["slike"] if s["vrsta"] != "km" and Path(s["putanja"]).exists()]
                if slike:
                    st.image(slike, width=200)


def kartica_obavijesti():
    nap = db.napomene_za_obavijestiti()
    if not nap:
        st.info("Nema stranaka koje treba obavijestiti.")
    for x in nap:
        st.write(f"Nalog #{x['nalog_id']}: {x['tekst']}")
        if st.button("Stranka obaviještena", key=f"ob_{x['id']}"):
            db.oznaci_obavijesten(x["id"])
            st.rerun()


def kartica_korisnici():
    for k in db.korisnici():
        st.write(f"{k['ime']} · {k['uloga']}")
    ime = st.text_input("Ime novog korisnika")
    uloga_n = st.selectbox("Uloga", list(db.ULOGE))
    pin_n = st.text_input("PIN novog korisnika", type="password")
    if st.button("Dodaj korisnika") and ime:
        db.dodaj_korisnika(ime, uloga_n, pin_n)
        st.rerun()


# ------------------------------------------------------------------ jedan ekran, kartice po ulozi
KARTICE = {
    "vlasnik": [("📅 Kalendar", kartica_kalendar), ("➕ Novi termin", kartica_termin),
                ("📝 Unos odrađenog posla", kartica_unatrag), ("🔧 Radionica danas", kartica_radionica),
                ("🔩 Dijelovi i otpremnice", kartica_dijelovi), ("🚗 Povijest vozila", kartica_povijest),
                ("📣 Obavijesti", kartica_obavijesti), ("👤 Korisnici", kartica_korisnici)],
    "administrator": [("📅 Kalendar", kartica_kalendar), ("➕ Novi termin", kartica_termin),
                      ("📝 Unos odrađenog posla", kartica_unatrag), ("🔩 Dijelovi i otpremnice", kartica_dijelovi),
                      ("🚗 Povijest vozila", kartica_povijest), ("📣 Obavijesti", kartica_obavijesti)],
    "mehanicar": [("🔧 Moji nalozi danas", kartica_radionica), ("🚗 Povijest vozila", kartica_povijest)],
}[uloga]

st.title("Radionica")
glavne = st.tabs([naziv for naziv, _ in KARTICE], key="glavna_kartica", on_change="rerun")
for kartica, (_, funkcija) in zip(glavne, KARTICE):
    if kartica.open:
        with kartica:
            funkcija()
