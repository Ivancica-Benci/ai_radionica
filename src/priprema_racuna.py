"""Priprema podataka iz izlaznih e-računa za strojno učenje i za uvoz u bazu.

  python src/priprema_racuna.py <mapa_s_xml> [<mapa2> ...]

Može primiti više mapa (npr. jednu po godini). Račun koji se pojavi u dvije mape (isti broj I isti
datum) uzima se jednom. Broj računa se ponavlja svake godine, zato se uspoređuje i datum.

Izlaz:
  data/anon/racuni_anon.csv        ANONIMIZIRANO, smije na GitHub (za strojno učenje)
  data/raw/povijest_iz_racuna.csv  OSOBNO/OSJETLJIVO (registracija, VIN, tekst opisa), samo za uvoz u bazu
  data/raw/.salt                   tajna za pseudonimizaciju vozila, NE objavljivati

Anonimizacija (data/anon):
  - nema registracije, VIN-a, teksta opisa, broja računa, podataka o kupcu ni iznosa u eurima
  - vozilo je zamijenjeno pseudonimom (HMAC-SHA256 s tajnom soli) da se ponovljeni dolasci mogu pratiti
  - datum je smanjen na mjesec, kilometri su zaokruženi na tisuće
  - ostaju: marka, radovi (šifre), grupe dijelova, naplaćeni sati, način plaćanja
"""
import hashlib
import hmac
import re
import secrets
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gradi_sifrarnik as G
import import_racuni

ROOT = Path(__file__).resolve().parent.parent

# marka -> riječi (model ili marka). Brojčani modeli (3008, 407...) traže se samo u polju s modelom.
MARKE = {
    "RENAULT": ["RENAULT", "MEGANE", "CLIO", "SCENIC", "MASTER", "TWINGO", "LAGUNA", "ESPACE", "KADJAR", "KANGOO",
                "CAPTUR", "TRAFIC", "KOLEOS", "TALISMAN", "FLUENCE", "MODUS", "THALIA", "SYMBOL"],
    "VW": ["VOLKSWAGEN", "VW", "GOLF", "POLO", "PASSAT", "TIGUAN", "TOURAN", "CADDY", "T-ROC", "TROC", "JETTA",
           "SHARAN", "TRANSPORTER", "AMAROK", "ARTEON", "BEETLE"],
    "OPEL": ["OPEL", "ASTRA", "CORSA", "INSIGNIA", "MOKKA", "CROSSLAND", "GRANDLAND", "GRANLAND", "ZAFIRA", "VECTRA",
             "MERIVA", "COMBO", "VIVARO", "AGILA", "ADAM"],
    "PEUGEOT": ["PEUGEOT", "PARTNER", "EXPERT", "BOXER", "RIFTER"],
    "FORD": ["FORD", "FOCUS", "FIESTA", "MONDEO", "KUGA", "C-MAX", "S-MAX", "TRANSIT", "GALAXY", "ECOSPORT"],
    "SKODA": ["SKODA", "FABIA", "OCTAVIA", "SUPERB", "RAPID", "YETI", "KODIAQ", "KAROQ", "ROOMSTER"],
    "SEAT": ["SEAT", "IBIZA", "LEON", "ALTEA", "TOLEDO", "ATECA"],
    "AUDI": ["AUDI"], "BMW": ["BMW"],
    "MERCEDES": ["MERCEDES", "SPRINTER", "VITO", "C-KLASA", "E-KLASA"],
    "NISSAN": ["NISSAN", "QASHQAI", "QASHKAI", "JUKE", "NOTE", "MICRA", "X-TRAIL", "X-TRAL", "PRIMERA", "ALMERA", "NAVARA", "PATHFINDER"],
    "HONDA": ["HONDA", "CIVIC", "HR-V", "JAZZ", "CR-V", "ACCORD"],
    "TOYOTA": ["TOYOTA", "YARIS", "COROLLA", "AURIS", "AVENSIS", "RAV4", "C-HR"],
    "HYUNDAI": ["HYUNDAI", "TUCSON", "SANTA FE", "ELANTRA", "GETZ", "I10", "I20", "I30", "IX35"],
    "KIA": ["KIA", "CEED", "SPORTAGE", "PICANTO", "SORENTO", "RIO"],
    "CITROEN": ["CITROEN", "BERLINGO", "XSARA", "JUMPY"],
    "FIAT": ["FIAT", "PUNTO", "PANDA", "DOBLO", "BRAVO", "STILO", "DUCATO", "TIPO"],
    "DACIA": ["DACIA", "DUSTER", "SANDERO", "LOGAN", "DOKKER", "LODGY"],
    "SUZUKI": ["SUZUKI", "SWIFT", "VITARA", "IGNIS", "JIMNY", "SX4"],
    "MAZDA": ["MAZDA", "CX-5", "CX-3"],
    "VOLVO": ["VOLVO", "XC60", "XC90"],
    "MINI": ["MINI"], "JEEP": ["JEEP"], "CHEVROLET": ["CHEVROLET"], "SMART": ["SMART"], "LANCIA": ["LANCIA"],
    "MITSUBISHI": ["MITSUBISHI"], "SUBARU": ["SUBARU"], "LEXUS": ["LEXUS"], "LAND ROVER": ["LAND ROVER"],
    "ALFA ROMEO": ["ALFA ROMEO", "ALFA", "GIULIETTA", "MITO"], "DAEWOO": ["DAEWOO"], "ROVER": ["ROVER"],
}
SAMO_U_MODELU = {  # kratki ili brojčani nazivi, previše dvosmisleni za slobodan tekst
    "PEUGEOT": ["107", "206", "207", "208", "307", "308", "407", "508", "2008", "3008", "5008"],
    "AUDI": ["A1", "A3", "A4", "A5", "A6", "Q3", "Q5", "Q7"],
    "VOLVO": ["V40", "V50", "V60", "V70", "S40", "S60", "S80"],
    "CITROEN": ["C1", "C2", "C3", "C4", "C5"],
    "BMW": ["1", "3", "5", "X1", "X3", "X5"], "FIAT": ["500"],
    "MERCEDES": ["A", "B", "C", "E", "S"],
}


def izvuci_marku(model_tekst: str, opis: str) -> str:
    kandidati = []
    for marka, rijeci in MARKE.items():
        for r in rijeci:
            for izvor, tekst in (("model", model_tekst), ("opis", opis)):
                m = re.search(rf"(?<![A-Z0-9]){re.escape(r)}(?![A-Z0-9])", tekst)
                if m:
                    kandidati.append((0 if izvor == "model" else 1, m.start(), marka))
    for marka, rijeci in SAMO_U_MODELU.items():
        for r in rijeci:
            if re.search(rf"(?<![A-Z0-9]){re.escape(r)}(?![A-Z0-9])", model_tekst):
                kandidati.append((0, 0, marka))
    return min(kandidati)[2] if kandidati else "NEPOZNATO"


def sol() -> bytes:
    f = ROOT / "data" / "raw" / ".salt"
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_text(secrets.token_hex(32))
    return f.read_text().strip().encode()


def pseudonim(registracija: str) -> str:
    if not registracija:
        return ""
    return "V" + hmac.new(sol(), registracija.encode(), hashlib.sha256).hexdigest()[:10]


def xml_datoteke(mapa):
    """Sve .xml datoteke u mapi i podmapama (bez obzira na velika/mala slova nastavka)."""
    return sorted(p for p in Path(mapa).rglob("*") if p.is_file() and p.suffix.lower() == ".xml")


def ucitaj(mapa) -> pd.DataFrame:
    redovi = []
    for f in xml_datoteke(mapa):
        d = import_racuni.parsiraj(f)
        if d["sati"] <= 0 or not float(d["ukupno_s_pdv"] or 0) > 0:
            continue                                   # storno i nulti računi se zanemaruju
        rad_sirovo = G.norm(d["opis_rada"])
        rad_n = G.ocisti(rad_sirovo)
        dio_n = re.sub(r"^UGR[A-Z\.,]*:?\s*", "", G.norm(d["opis_dijelova"]))
        vin = G.VIN_RE.search(rad_sirovo)
        km = G.KM_RE.search(rad_sirovo)
        km_v = int(re.sub(r"\D", "", km.group(1) or km.group(2))) if km else None
        redovi.append({
            "broj_racuna": d["broj_racuna"], "datum": d["datum"],
            "registracija": d["registracija"], "registracija_nesklad": bool(d["registracija_nesklad"]),
            "vin": vin.group(0) if vin else "",
            "marka": izvuci_marku(G.norm(d["model_tekst"]), rad_sirovo),
            "model_tekst": d["model_tekst"],
            "km": km_v if km_v and 1000 <= km_v <= 999999 else None,
            "naplaceni_sati": d["sati"], "nacin_placanja": d["nacin_placanja"],
            "rad_sifre": ",".join(sorted(G.pogoci(G.RADOVI, rad_n))),
            "dio_grupe": ",".join(sorted(G.pogoci(G.DIJELOVI, dio_n))),
            "opis_rada": d["opis_rada"], "opis_dijelova": d["opis_dijelova"],
        })
    return pd.DataFrame(redovi)


def ucitaj_sve(mape) -> pd.DataFrame:
    dijelovi = [ucitaj(m) for m in mape]
    df = pd.concat([d for d in dijelovi if len(d)], ignore_index=True)
    prije = len(df)
    df = df.drop_duplicates(["broj_racuna", "datum"]).sort_values("datum", kind="stable").reset_index(drop=True)
    print(f"Mapa: {len(mape)} | valjanih računa: {prije} | dvostrukih uklonjeno: {prije - len(df)} | ostaje: {len(df)}")
    return df


def pokrivenost(df: pd.DataFrame) -> pd.DataFrame:
    """Po godini: koliko računa ima barem jedan prepoznat rad / grupu dijelova iz šifrarnika."""
    g = df.assign(godina=df["datum"].str[:4])
    return g.groupby("godina").agg(
        racuna=("broj_racuna", "size"),
        s_radom=("rad_sifre", lambda s: round((s != "").mean(), 3)),
        s_dijelom=("dio_grupe", lambda s: round((s != "").mean(), 3)),
        s_km=("km", lambda s: round(s.notna().mean(), 3)),
        prosjek_sati=("naplaceni_sati", lambda s: round(s.mean(), 2)),
    ).reset_index()


def nepokrivene_rijeci(df: pd.DataFrame, min_racuna=15) -> pd.DataFrame:
    """Česte riječi iz opisa rada u računima bez ijednog prepoznatog rada (za dopunu šifrarnika).
    Samo riječi od slova (bez brojeva, registracija, VIN-a), koje se javljaju u barem min_racuna računa."""
    brojac = Counter()
    for t in df.loc[df["rad_sifre"] == "", "opis_rada"]:
        rijeci = set(re.findall(r"[A-Z]{4,}", G.ocisti(G.norm(t))))
        brojac.update(rijeci)
    return pd.DataFrame([(w, n) for w, n in brojac.most_common() if n >= min_racuna], columns=["rijec", "racuna"])


def main(*mape):
    df = ucitaj_sve(mape)
    raw = ROOT / "data" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    df.to_csv(raw / "povijest_iz_racuna.csv", index=False, sep=";", encoding="utf-8-sig")

    anon = pd.DataFrame({
        "id": [f"R{i:05d}" for i in range(1, len(df) + 1)],
        "mjesec": df["datum"].str[:7],
        "vozilo": df["registracija"].map(pseudonim),
        "marka": df["marka"],
        "km_tisuce": (df["km"] / 1000).round().astype("Int64"),
        "naplaceni_sati": df["naplaceni_sati"],
        "nacin_placanja": df["nacin_placanja"],
        "rad_sifre": df["rad_sifre"],
        "dio_grupe": df["dio_grupe"],
    })
    out = ROOT / "data" / "anon"
    out.mkdir(parents=True, exist_ok=True)
    anon.to_csv(out / "racuni_anon.csv", index=False)
    (ROOT / "results").mkdir(exist_ok=True)
    pok = pokrivenost(df)
    pok.to_csv(ROOT / "results" / "pokrivenost_po_godini.csv", index=False)
    nepokrivene_rijeci(df).to_csv(raw / "nepokrivene_rijeci.csv", index=False, sep=";", encoding="utf-8-sig")
    print(f"Računa: {len(df)} | marka poznata: {(df.marka != 'NEPOZNATO').mean():.0%} | s km: {df.km.notna().mean():.0%} "
          f"| s registracijom: {(df.registracija != '').mean():.0%} | za provjeru (nesklad registracije): {df.registracija_nesklad.sum()}")
    print("Po godini:\n", pok.to_string(index=False))
    print("Marke:", df.marka.value_counts().head(12).to_dict())
    return df, anon


if __name__ == "__main__":
    main(*sys.argv[1:])
