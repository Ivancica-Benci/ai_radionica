"""Gradi šifrarnike (sustavi, radovi, dijelovi) iz izlaznih e-računa (UBL XML).

  python src/gradi_sifrarnik.py <mapa_s_xml> [<mapa2> ...]   (npr. jedna mapa po godini, 2021.-2026.)

Izlaz (config/): sifrarnik_radova.csv, sifrarnik_dijelova.csv, rad_dijelovi.csv, ulja_motora.csv,
                 proizvodjaci.csv
Izlaz (data/raw/, NE objavljivati): povijest_sifrarnik.csv (VIN, registracija, km po računu; za uvoz u bazu koristi se povijest_iz_racuna.csv iz priprema_racuna.py)

Pravila pridjeljivanja su ključne riječi (regex) nad opisom rada i dijelova. Zato su brojke
orijentacijske: pregledaj ih i ispravi pravila u RADOVI i DIJELOVI ispod.
"""
import re
import statistics
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import import_racuni

ROOT = Path(__file__).resolve().parent.parent
VIN_RE = re.compile(r"\b(?=[A-HJ-NPR-Z0-9]*\d)(?=[A-HJ-NPR-Z0-9]*[A-Z])[A-HJ-NPR-Z0-9]{17}\b")
KM_RE = re.compile(r"\b(\d{1,3}[ .]?\d{3})\s?KM\b|\bNA\s+(\d{1,3}[ .]?\d{3})\b")
REG_RE = re.compile(r"\b[A-Z]{2}\s?-?\s?\d{3,4}\s?-?\s?[A-Z]{1,2}\b")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).replace("Đ", "D").replace("đ", "d").upper()
    return re.sub(r"\s+", " ", s).strip()


def ocisti(s: str) -> str:
    """Ukloni VIN, kilometre i registraciju da ne smetaju pri prepoznavanju radova."""
    s = VIN_RE.sub(" ", s)
    s = KM_RE.sub(" ", s)
    s = REG_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s)


def segmenti(s: str):
    return [x.strip() for x in re.split(r"\s/\s|\s\|\s|\n", s) if x.strip()]


def R(p):
    rx = re.compile(p)
    return lambda s: bool(rx.search(s))


PR = R(r"(?:\bPR\b|\bPR[\.,]|PREDN)")
STR = R(r"(?:\bSTR\b|\bSTR[\.,]|STRAZN)")
PLOC = R(r"PLOCIC")
DISKOV = R(r"DISKOV")

# (šifra, sustav, naziv, funkcija(segment))
RADOVI = [
    ("S01", "Servis i održavanje", "Servis vozila / sve kontrole", R(r"SERVIS|SVE KONTROLE|PREGLED VOZIL|REDOVN")),
    ("S02", "Servis i održavanje", "Zamjena ulja motora i filtera ulja", R(r"(?:ZAMJ|IZMJ)[A-Z\.]* ?(MOTORNOG )?ULJ|ULJA I FILTER|FILTERA ULJA|F[\., ]? ?ULJ|ZAMJ.*ULJE")),
    ("S03", "Servis i održavanje", "Zamjena filtera kabine", R(r"KABIN|PUTNICKOG|PUT\.? ?PROSTOR")),
    ("S04", "Servis i održavanje", "Zamjena filtera zraka", R(r"FILTERA? ZRAK|F[\., ]ZRAK|I ZRAKA|SVIH FILTERA")),
    ("S05", "Servis i održavanje", "Zamjena filtera goriva", R(r"FILTERA? GORIV|F[\., ]GORIV|GORIVA.*FILTER|UKLJUCUJUCI I GORIVA")),
    ("S06", "Servis i održavanje", "Zamjena svjećica", R(r"SVJECIC")),
    ("S07", "Servis i održavanje", "Reset servisne signalizacije", R(r"SIGNALIZACIJ")),
    ("S08", "Servis i održavanje", "Veliki servis (tako naveden u opisu)", R(r"VELIKI SERVIS|VELIKI I MALI|VELIKI SERVIS")),
    ("S09", "Servis i održavanje", "Mali servis (tako naveden u opisu)", R(r"MALI SERVIS")),
    ("S10", "Servis i održavanje", "Priprema za tehnički pregled", R(r"TEHNICK")),
    ("K01", "Kočnice", "Zamjena prednjih pločica", lambda s: PR(s) and PLOC(s) and not DISKOV(s)),
    ("K02", "Kočnice", "Zamjena prednjih diskova i pločica", lambda s: PR(s) and DISKOV(s)),
    ("K03", "Kočnice", "Zamjena stražnjih pločica", lambda s: STR(s) and PLOC(s) and not DISKOV(s)),
    ("K04", "Kočnice", "Zamjena stražnjih diskova i pločica", lambda s: STR(s) and DISKOV(s)),
    ("K05", "Kočnice", "Zamjena diskova/pločica (strana nije navedena)", lambda s: (PLOC(s) or DISKOV(s)) and not PR(s) and not STR(s)),
    ("K06", "Kočnice", "Zamjena kočione tekućine", R(r"KOC[A-Z\.]* ?(ULJE|TEKUC)")),
    ("K07", "Kočnice", "Kontrola i popravak kočnica", R(r"KOCNIC|KOCION")),
    ("O01", "Ovjes i upravljanje", "Zamjena amortizera", R(r"AMORTIZER")),
    ("O02", "Ovjes i upravljanje", "Zamjena dosjeda i ležajeva amortizera", R(r"DOSJED|NOSACA? AMORT|LEZAJ.*AMORT")),
    ("O03", "Ovjes i upravljanje", "Zamjena opruga", R(r"OPRUG")),
    ("O04", "Ovjes i upravljanje", "Zamjena spona, krajnika i kugli", R(r"SPON[AEI]|KRAJNIK|KUGL")),
    ("O05", "Ovjes i upravljanje", "Zamjena stabilizatora", R(r"STABILIZ")),
    ("O06", "Ovjes i upravljanje", "Zamjena ležaja kotača", R(r"LEZAJ[A-Z]* KOTAC|LEZAJ[A-Z]* PREDN|LEZAJ[A-Z]* STRAZN")),
    ("O07", "Ovjes i upravljanje", "Upravljački mehanizam (letva, manžete)", R(r"LETV|MANZET|SERVO|UPRAVLJAC")),
    ("O08", "Ovjes i upravljanje", "Kontrola ovjesa", R(r"KONTROLA OVJES|OVJES")),
    ("O09", "Ovjes i upravljanje", "Zamjena ramena i ruku ovjesa", R(r"RAMEN|\bRAME\b|RUKE? OVJES|ANKER PLOC")),
    ("X01", "Karoserija i oprema", "Brisači, farovi, brave, zračni jastuk", R(r"BRISAC|\bFAR[AO]?\b|FARA\b|BRAV|JASTUK|VENTILACIJ")),
    ("M01", "Motor", "Kontrola rada motora", R(r"KONTROLA RADA MOTORA|KONT\.? ?RADA MOTORA")),
    ("M02", "Motor", "Zamjena nosača motora", R(r"NOSAC[A-Z]* MOTORA|NOSAC[A-Z]* MJENJAC")),
    ("M03", "Motor", "Zamjena brtve poklopca ventila", R(r"POKLOP[A-Z]* VENTIL|BRTV[A-Z]* POKLOP")),
    ("M04", "Motor", "Glava motora / brtva glave", R(r"GLAVE|BRTV[A-Z]* GLAV")),
    ("M05", "Motor", "Zamjena semeringa radilice/bregaste", R(r"SEMERING|SIMERING|RADIJALN[A-Z]* BRTV")),
    ("M06", "Motor", "Zamjena remena razvoda / lanca (veliki servis)", R(r"ZUPCAST|ZUP\.|DISTRIBUCIJ|RAZVOD|LANAC")),
    ("M07", "Motor", "Zamjena višekanalnog remena i natezača", R(r"KANALN|KLINAST|NATEZAC|NATEZ\b")),
    ("M08", "Motor", "Turbo", R(r"TURBO")),
    ("H01", "Hlađenje", "Zamjena antifriza (rashladne tekućine)", R(r"ANTIFRIZ|RASHLADN[A-Z]* TEKUC|PRANJE.*RASHLAD")),
    ("H02", "Hlađenje", "Zamjena termostata", R(r"TERMOSTAT")),
    ("H03", "Hlađenje", "Zamjena hladnjaka", R(r"HLADNJAK")),
    ("H04", "Hlađenje", "Zamjena pumpe vode", R(r"PUMP[AEUOM]* VODE|PUMPOM VODE")),
    ("H05", "Hlađenje", "Popravak curenja / cijevi rashladnog sustava", R(r"CURENJA|CIJEV|FLANS|RASHLADN")),
    ("G01", "Gorivo i ubrizgavanje", "Zamjena injektora", R(r"INJEKTOR")),
    ("G02", "Gorivo i ubrizgavanje", "Regulator tlaka goriva", R(r"REGULATOR[A-Z]* TLAKA|TLAKA GORIVA")),
    ("G03", "Gorivo i ubrizgavanje", "Pumpa goriva", R(r"PUMP[AEU]* GORIV")),
    ("P01", "Prijenos", "Servis mjenjača (ulje mjenjača)", R(r"SERVIS MJENJAC|ULJA? MJENJAC|MJENJACU|ULJA U MJENJ")),
    ("P02", "Prijenos", "Zamjena kvačila", R(r"(?:ZAMJ|IZMJ)[A-Z\.]* ?(SETA )?KVACIL|KVACILA.*ZAMJ|SET KVACILA")),
    ("P03", "Prijenos", "Kontrola kvačila", R(r"KONTROLA KVACIL")),
    ("P04", "Prijenos", "Popravak mjenjača / mehatronike", R(r"MEHATRONIK|REPARACIJ[A-Z]* .*MJENJAC|KONTROLA RADA MJENJAC")),
    ("P05", "Prijenos", "Zamašnjak", R(r"ZAMASNJAK")),
    ("P06", "Prijenos", "Zamjena / demontaža mjenjača", R(r"ZAMJENA MJENJAC|DEMONTAZA.*MJENJAC|CILINDRA KVACIL|SEMERINZI MJENJAC|KONTROLA MJENJAC")),
    ("C01", "Klima", "Servis i punjenje klime", R(r"KLIM[AEU]")),
    ("C02", "Klima", "Kompresor / kondenzator klime", R(r"KOMPRESOR|KONDENZATOR")),
    ("E01", "Električni sustav", "Akumulator", R(r"AKUMULATOR|\bAKU\b")),
    ("E02", "Električni sustav", "Alternator / kontrola punjenja", R(r"ALTERNATOR|KONTROLA PUNJENJA")),
    ("E03", "Električni sustav", "Anlaser (elektropokretač)", R(r"ANLASER|ELEKTROPOKRETAC")),
    ("E04", "Električni sustav", "Grijači / žarne svjećice", R(r"GRIJAC|ZARN")),
    ("E05", "Električni sustav", "Senzori i prekidači", R(r"SENZOR|SONDA|PREKIDAC")),
    ("E06", "Električni sustav", "Ožičenje i električne kontrole", R(r"OZICENJ|ELEKTRIK")),
    ("E07", "Električni sustav", "Žarulje i rasvjeta", R(r"ZARULJ|ZAROVK|SVJETL")),
    ("I01", "Ispuh i emisije", "Regeneracija / čišćenje filtera čestica (DPF)", R(r"REGENERACIJ|FILTERA? CESTIC|\bDPF\b")),
    ("I02", "Ispuh i emisije", "EGR ventil", R(r"\bEGR\b")),
    ("I03", "Ispuh i emisije", "Ispuh, katalizator, lambda sonda", R(r"ISPUH|ISPUS|AUSPUH|KATALIZ|LAMBDA")),
    ("D01", "Dijagnostika", "Dijagnostika vozila", R(r"DIJAGNOST|DIAGNOST|\bDIAG\b")),
    ("T01", "Gume i kotači", "Zamjena guma / balansiranje", R(r"\bGUM[AEI]\b|BALANS|PREMJESTANJE KOTAC")),
]

# (šifra, sustav, grupa dijelova, funkcija(segment))
DIJELOVI = [
    ("DS01", "Servis i održavanje", "Filter ulja", R(r"F[\., ]? ?ULJ|FILTER ULJ|ULJE FILTER|ULJE.*F[\., ]ULJ|ULJE, F")),
    ("DS02", "Servis i održavanje", "Filter kabine", R(r"KABIN|PUT\.? ?PROST|PUTNICK")),
    ("DS03", "Servis i održavanje", "Filter zraka", R(r"F[\., ]? ?ZRAK|FILTER ZRAK")),
    ("DS04", "Servis i održavanje", "Filter goriva", R(r"F[\., ]? ?GORIV|FILTER GORIV")),
    ("DS05", "Servis i održavanje", "Ulje motora", R(r"\b\d{1,2}W-? ?\d{2}\b")),
    ("DS06", "Servis i održavanje", "Ulje mjenjača", R(r"ULJE (AUTO|MJENJAC)|MJENJAC.*ULJE|ULJE AUTO")),
    ("DS07", "Servis i održavanje", "Svjećice", R(r"SVJECIC")),
    ("DS08", "Servis i održavanje", "Potrošni materijal", R(r"\bP[\., ]? ?MAT|POTR|\bPOT[\.,]? ?MAT|\bPMAT")),
    ("DK01", "Kočnice", "Pločice prednje", lambda s: PR(s) and PLOC(s) and not DISKOV(s)),
    ("DK02", "Kočnice", "Pločice stražnje", lambda s: STR(s) and PLOC(s) and not DISKOV(s)),
    ("DK03", "Kočnice", "Diskovi prednji", lambda s: (PR(s) or R(r"PREDNJI KOC")(s)) and DISKOV(s)),
    ("DK04", "Kočnice", "Diskovi stražnji", lambda s: STR(s) and DISKOV(s)),
    ("DK05", "Kočnice", "Kočiona tekućina", R(r"KOC[A-Z\.]* ?(ULJE|TEKUC)|KOCIONO")),
    ("DK06", "Kočnice", "Kočione čeljusti", R(r"CELJUST")),
    ("DM01", "Motor", "Set razvoda / zupčasti remen", R(r"ZUPCAST|\bZUP\b|RAZVOD|GRT ZUP")),
    ("DM02", "Motor", "Višekanalni remen / set s natezačem", R(r"KANALN|KLINAST")),
    ("DM03", "Motor", "Natezač i valjčići", R(r"NATEZ|ROLICA|\bNAT\b")),
    ("DM04", "Motor", "Pumpa vode", R(r"PUMPA VODE|P\.VODE|PUMPOM VODE")),
    ("DM05", "Motor", "Semering / brtva radilice", R(r"SEMERING|SIMERING|RADIJALN[A-Z]* BRTV")),
    ("DM06", "Motor", "Brtva poklopca ventila", R(r"BRTV[A-Z]* POKLOP|POKLOP[A-Z]* VENTIL")),
    ("DM07", "Motor", "Nosač motora", R(r"NOSAC[A-Z]* MOTORA")),
    ("DM08", "Motor", "Podloške injektora", R(r"PODLOSK")),
    ("DM09", "Motor", "Lanac razvoda", R(r"LANAC")),
    ("DM10", "Motor", "Ostale brtve", R(r"BRTV")),
    ("DO01", "Ovjes i upravljanje", "Amortizeri", R(r"AMORTIZER")),
    ("DO02", "Ovjes i upravljanje", "Opruge", R(r"OPRUG")),
    ("DO03", "Ovjes i upravljanje", "Dosjedi i ležajevi amortizera", R(r"DOSJED|LEZAJ[A-Z]* AMORT")),
    ("DO04", "Ovjes i upravljanje", "Krajnici i spone", R(r"KRAJNIK|SPON[AEI]")),
    ("DO05", "Ovjes i upravljanje", "Kugle ovjesa", R(r"KUGL")),
    ("DO06", "Ovjes i upravljanje", "Stabilizator", R(r"STABILIZ")),
    ("DO07", "Ovjes i upravljanje", "Ležaj kotača", R(r"LEZAJ")),
    ("DO08", "Ovjes i upravljanje", "Letva / manžete upravljanja", R(r"LETV|MANZET")),
    ("DH01", "Hlađenje", "Antifriz / rashladna tekućina", R(r"ANTIFRIZ|RASHLADN")),
    ("DH02", "Hlađenje", "Termostat i kućište termostata", R(r"TERMOSTAT")),
    ("DH03", "Hlađenje", "Hladnjak", R(r"HLADNJAK")),
    ("DH04", "Hlađenje", "Cijevi i flanše rashladnog sustava", R(r"CIJEV|FLANS")),
    ("DG01", "Gorivo i ubrizgavanje", "Injektori", R(r"INJEKTOR")),
    ("DG02", "Gorivo i ubrizgavanje", "Regulator / pumpa goriva", R(r"REGULATOR|PUMP[AEU]* GORIV")),
    ("DP01", "Prijenos", "Kvačilo (set)", R(r"KVACIL|\bLUK\b|\bSACHS\b")),
    ("DE01", "Električni sustav", "Akumulator", R(r"AKUMULATOR|\bAKU\b")),
    ("DE02", "Električni sustav", "Grijači / žarne svjećice", R(r"GRIJAC|ZARN")),
    ("DE03", "Električni sustav", "Anlaser / alternator", R(r"ELEKTROPOKRETAC|ANLASER|ALTERNATOR")),
    ("DE04", "Električni sustav", "Senzori i prekidači", R(r"SENZOR|PREKIDAC|SONDA")),
    ("DC01", "Klima", "Dijelovi klime", R(r"KLIM")),
    ("DI01", "Ispuh i emisije", "EGR", R(r"\bEGR\b")),
    ("DI02", "Ispuh i emisije", "Ispušna grana / brtve ispuha", R(r"ISPUSN|ISPUH|AUSPUH|KATALIZ")),
]

PROIZVODJACI = ["CONTI", "TRW", "ATE", "FAG", "OEM", "LUK", "SACHS", "MANN", "BOSCH", "CASTROL", "MOTUL", "TOTAL",
                "ELF", "SHELL", "MOBIL", "SKF", "KYB", "MONROE", "GATES", "DAYCO", "INA", "FEBI", "TEXTAR", "BREMBO",
                "VALEO", "DENSO", "NGK", "VARTA", "FILTRON", "HENGST", "MAHLE", "KNECHT", "VICTOR REINZ", "REINZ", "ELRING",
                "LEMFORDER", "MEYLE", "SWAG", "FERODO", "ZIMMERMANN", "FAI", "NTN", "SNR", "ASPL", "STARLINE"]


def pogoci(lista, tekst):
    seg = segmenti(tekst)
    return {sifra for sifra, _, _, fn in lista if any(fn(s) for s in seg)}


def main(*mape):
    files = sorted(p for m in mape for p in Path(m).rglob("*") if p.is_file() and p.suffix.lower() == ".xml")
    racuni, vidjeni = [], set()
    for f in files:
        d = import_racuni.parsiraj(f)
        if (d["broj_racuna"], d["datum"]) in vidjeni:      # isti račun u dvije mape
            continue
        vidjeni.add((d["broj_racuna"], d["datum"]))
        rad, dio = norm(d["opis_rada"]), norm(d["opis_dijelova"])
        racuni.append({**d, "rad_n": ocisti(rad), "dio_n": re.sub(r"^UGR[A-Z\.,]*:?\s*", "", dio),
                       "rad_sirovo": rad})
    ukupno = len(racuni)
    valjani = [r for r in racuni if r["sati"] > 0 and float(r["ukupno_s_pdv"] or 0) > 0]
    print(f"Računa: {ukupno} | valjanih (sati>0, iznos>0): {len(valjani)} | storno/nula: {ukupno - len(valjani)}")
    print("Valjanih po godini:", dict(sorted(Counter(r["datum"][:4] for r in valjani).items())))

    for r in valjani:
        r["radovi"] = pogoci(RADOVI, r["rad_n"])
        r["dijelovi"] = pogoci(DIJELOVI, r["dio_n"])
    bez_pogodka = [r for r in valjani if not r["radovi"]]
    print(f"Računi bez prepoznatog rada: {len(bez_pogodka)} ({len(bez_pogodka) / len(valjani):.1%})")

    SPEC_IZUZETI = {"S01", "S07"}   # općeniti, ne određuju vrstu rada
    redovi = []
    for sifra, sustav, naziv, _ in RADOVI:
        pog = [r for r in valjani if sifra in r["radovi"]]
        samostalni = [r["sati"] for r in pog if (r["radovi"] - SPEC_IZUZETI) == {sifra}]
        redovi.append({"sifra": sifra, "sustav": sustav, "naziv": naziv, "broj_racuna": len(pog),
                       "udio_posto": round(100 * len(pog) / len(valjani), 1),
                       "samostalnih_racuna": len(samostalni),
                       "medijan_naplacenih_sati_samostalno": round(statistics.median(samostalni), 2) if len(samostalni) >= 5 else ""})
    cfg = ROOT / "config"
    pd.DataFrame(redovi).sort_values(["sustav", "broj_racuna"], ascending=[True, False]).to_csv(
        cfg / "sifrarnik_radova.csv", index=False, encoding="utf-8")

    # dijelovi: broj pojavljivanja i primjeri naziva
    primjeri = defaultdict(Counter)
    for r in valjani:
        for seg in segmenti(r["dio_n"]):
            for sifra, _, _, fn in DIJELOVI:
                if fn(seg):
                    primjeri[sifra][seg[:45]] += 1
    dred = []
    for sifra, sustav, grupa, _ in DIJELOVI:
        n = sum(1 for r in valjani if sifra in r["dijelovi"])
        dred.append({"sifra": sifra, "sustav": sustav, "grupa_dijelova": grupa, "broj_racuna": n,
                     "primjeri_naziva": " ; ".join(k for k, _ in primjeri[sifra].most_common(3))})
    pd.DataFrame(dred).sort_values(["sustav", "broj_racuna"], ascending=[True, False]).to_csv(
        cfg / "sifrarnik_dijelova.csv", index=False, encoding="utf-8")

    # koji se dijelovi uz koji rad najčešće javljaju (osnova za preporuku dijelova)
    naz_d = {s: g for s, _, g, _ in DIJELOVI}
    naz_r = {s: n for s, _, n, _ in RADOVI}
    rd = []
    for sifra in naz_r:
        pog = [r for r in valjani if sifra in r["radovi"] and r["dijelovi"] is not None]
        if len(pog) < 8:
            continue
        brojac = Counter(d for r in pog for d in r["dijelovi"])
        for d, n in brojac.most_common():
            if n / len(pog) >= 0.15:
                rd.append({"rad_sifra": sifra, "rad": naz_r[sifra], "racuna_s_radom": len(pog),
                           "dio_sifra": d, "grupa_dijelova": naz_d[d], "racuna": n, "udio_posto": round(100 * n / len(pog), 1)})
    pd.DataFrame(rd).to_csv(cfg / "rad_dijelovi.csv", index=False, encoding="utf-8")

    # ulja
    tekst_d = " ".join(r["dio_n"] for r in valjani)
    vis = Counter(re.sub(r"[- ]", "", m) for m in re.findall(r"\b(\d{1,2}W-? ?\d{2})\b", tekst_d))
    pd.DataFrame(vis.most_common(), columns=["viskoznost", "broj"]).to_csv(cfg / "ulja_motora.csv", index=False)
    pr = Counter()
    for r in valjani:
        for p in PROIZVODJACI:
            if re.search(rf"\b{re.escape(p)}\b", r["dio_n"]):
                pr[p] += 1
    pd.DataFrame(pr.most_common(), columns=["proizvodjac", "broj_racuna"]).to_csv(cfg / "proizvodjaci.csv", index=False)

    # povijest po računu (osjetljivo)
    raw = ROOT / "data" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    povijest = []
    for r in valjani:
        tekst = r["rad_sirovo"]
        vin = VIN_RE.search(tekst)
        km = KM_RE.search(tekst)
        km_v = int(re.sub(r"\D", "", km.group(1) or km.group(2))) if km else None
        povijest.append({"broj_racuna": r["broj_racuna"], "datum": r["datum"], "vin": vin.group(0) if vin else "",
                         "registracija": r["registracija"], "km": km_v if km_v and 1000 <= km_v <= 999999 else "",
                         "sati": r["sati"], "ukupno_s_pdv": r["ukupno_s_pdv"], "nacin_placanja": r["nacin_placanja"],
                         "radovi": ",".join(sorted(r["radovi"]))})
    pov = pd.DataFrame(povijest)
    pov.to_csv(raw / "povijest_sifrarnik.csv", index=False, sep=";", encoding="utf-8-sig")
    print(f"S VIN-om: {(pov.vin != '').mean():.0%} | s registracijom: {(pov.registracija != '').mean():.0%} | s km: {(pov.km != '').mean():.0%}")

    # neprepoznato: što dodati u pravila
    nepr = Counter()
    for r in bez_pogodka:
        for s in segmenti(r["rad_n"]):
            nepr[s[:60]] += 1
    print(f"\nVrsta radova: {len(RADOVI)} u {len({x[1] for x in RADOVI})} sustava | grupa dijelova: {len(DIJELOVI)} | "
          f"parova rad-dio (udio >= 15 %): {len(rd)}")
    # neprepoznati opisi se NE ispisuju (mogu sadržavati osobne podatke); spremaju se u data/raw za ručni pregled
    pd.DataFrame(nepr.most_common(100), columns=["opis", "racuna"]).to_csv(
        raw / "neprepoznati_opisi.csv", index=False, sep=";", encoding="utf-8-sig")
    return racuni, valjani


if __name__ == "__main__":
    main(*sys.argv[1:])
