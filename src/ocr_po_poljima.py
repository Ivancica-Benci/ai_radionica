"""Pristup B: OCR + traženje OZNAKE polja (D.1, D.3, B, P.1...) i čitanje teksta
desno od nje u istom retku. Iskorištava strukturu dokumenta (tablica oznaka i vrijednosti)."""
import re

from ocr_common import ocr_tokeni, ucitaj_sliku
from vin_check import ocisti_vin

# oznaka na dozvoli -> ime polja u bazi
CILJNE = {
    "D.1": "marka",
    "D.3": "model",
    "E": "vin",
    "B": "datum_b",
    "P.1": "obujam_cm3",
    "P.2": "snaga_kw",
    "P.3": "gorivo",
    "(14)": "tip_model",
}
# ostale oznake: služe samo da znamo gdje vrijednost završava
OSTALE = {"J", "D.2", "(2)", "(3)", "(4)", "F.1", "F.2", "G", "(5)", "K", "P.4", "S.1",
          "R", "(6)", "(7)", "(8)", "T", "L", "(9)", "(11)", "(12)", "(13)", "(16)",
          "U.1", "U.2", "V.7", "V.9"}
OZNAKE = set(CILJNE) | OSTALE

LIJEVA_GRANICA = 0.30   # lijeva legenda (mutna) je ispod 30% širine slike: ignoriramo je
MAX_RAZMAK = 0.15       # najveći razmak između riječi u istom polju (udio širine slike)


def norm_oznaka(t: str) -> str:
    t = t.strip().upper().replace(",", ".").replace(" ", "")
    m = re.fullmatch(r"[\(\[\{](\d{1,2})[\)\]\}]?|(\d{1,2})[\)\]\}]", t)
    if m:
        return f"({m.group(1) or m.group(2)})"
    m = re.fullmatch(r"([DPFSUV])(\d)", t)
    if m:
        return f"{m.group(1)}.{m.group(2)}"
    return t


def _cisti_tekst(t: dict) -> dict:
    t = dict(t)
    t["text"] = t["text"].strip().strip("|\\_~=—-").strip() or t["text"]
    return t


def razdvoji(t: dict):
    """Ako je OCR spojio oznaku i vrijednost u jedan okvir ("D.1 VOLKSWAGEN"), razdvoji ih."""
    m = re.match(r"^(\S+)\s+(.+)$", t["text"])
    if m and norm_oznaka(m.group(1)) in OZNAKE:
        sirina = t["x2"] - t["x1"]
        granica = t["x1"] + sirina * len(m.group(1)) / max(len(t["text"]), 1)
        return [dict(t, text=m.group(1), x2=granica), dict(t, text=m.group(2), x1=granica)]
    return [t]


def _vrijednost_desno(L, tok, sirina):
    red = [T for T in tok
           if T is not L
           and T["x1"] >= L["x2"] - 0.2 * L["h"]
           and abs(T["cy"] - L["cy"]) <= 0.7 * max(L["h"], T["h"])]
    red.sort(key=lambda t: t["x1"])
    dijelovi, zadnji = [], L["x2"]
    for T in red:
        if T["oznaka"] in OZNAKE:      # naišli smo na sljedeću oznaku
            break
        if T["x1"] - zadnji > MAX_RAZMAK * sirina:
            break
        dijelovi.append(T["text"])
        zadnji = T["x2"]
    return " ".join(dijelovi).strip()


GORIVA = ["Diesel", "Benzin", "Elektro", "Hibrid", "LPG", "CNG", "Plin"]


def _gorivo(v: str) -> str:
    """Gorivo je zatvoren skup vrijednosti, pa pogrešan OCR približno uparimo s popisom."""
    import difflib
    for rijec in v.replace("|", " ").split():
        m = difflib.get_close_matches(rijec.capitalize(), GORIVA, n=1, cutoff=0.6)
        if m:
            return m[0]
    return v.strip()


def ocisti(polje: str, v: str) -> str:
    v = v.strip()
    if polje == "vin":
        v = ocisti_vin(v)
        return v[:17] if len(v) > 17 else v
    if polje == "datum_b":
        m = re.search(r"\d{2}\s?[.,]\s?\d{2}\s?[.,]\s?\d{4}", v)
        return re.sub(r"\s", "", m.group(0)).replace(",", ".") if m else v
    if polje in ("obujam_cm3", "snaga_kw"):
        v = v.replace("O", "0").replace("o", "0").replace("I", "1").replace("l", "1")
        m = re.search(r"\d+", v)
        return m.group(0) if m else ""
    if polje in ("marka", "model"):
        v = " ".join(w for w in v.split() if len(w) > 1)
        return v.upper()
    if polje == "gorivo":
        return _gorivo(v)
    return v


def izvuci_polja(tokeni: list, sirina: int) -> dict:
    """Čista funkcija (bez OCR-a) da se može testirati na simuliranim podacima."""
    tok = []
    for t in tokeni:
        tok.extend(razdvoji(t))
    for t in tok:
        t["oznaka"] = norm_oznaka(t["text"])

    rezultat = {}
    for oznaka, polje in CILJNE.items():
        najbolji = None
        for L in tok:
            if L["oznaka"] != oznaka or L["x1"] < LIJEVA_GRANICA * sirina:
                continue
            vrijednost = _vrijednost_desno(L, tok, sirina)
            if vrijednost and (najbolji is None or L["conf"] > najbolji[0]):
                najbolji = (L["conf"], vrijednost)
        rezultat[polje] = ocisti(polje, najbolji[1] if najbolji else "")
    return rezultat



# --- Pristup uz geometriju tablice ------------------------------------------------
# Redoslijed redaka u lijevom stupcu tablice (isti na svim hrvatskim dozvolama).
REDOSLIJED = {"J": 0, "D.1": 1, "D.2": 2, "D.3": 3, "E": 4, "(2)": 5, "(3)": 6, "B": 7,
              "F.1": 8, "G": 9, "K": 10, "P.1": 11, "P.3": 12, "P.4": 13, "R": 14,
              "(6)": 15, "(8)": 16, "L": 17, "(13)": 18}
DRUGI_STUPAC = {"(4)", "F.2", "(5)", "P.2", "S.1", "(7)", "T", "(9)"}
# polje -> (indeks retka, ima li redak drugi stupac)
GEO_POLJA = {"marka": (1, False), "model": (3, False), "vin": (4, False),
             "datum_b": (7, True), "obujam_cm3": (11, True), "gorivo": (12, False)}


def izvuci_polja_geometrija(tokeni: list, sirina: int):
    """Čitanje po položaju retka: OCR često loše pročita OZNAKE (D.3, E, P.1...), a
    vrijednosti dobro. Zato iz onih oznaka koje je prepoznao izračunamo gdje bi
    trebao biti svaki redak tablice i čitamo vrijednost u tom retku.
    Vraća None ako se tablica ne može pouzdano poravnati."""
    import numpy as np

    tok = [_cisti_tekst(t) for t in tokeni]
    sve = []
    for t in tok:
        sve.extend(razdvoji(t))
    for t in sve:
        t["oznaka"] = norm_oznaka(t["text"])

    lijeve = [t for t in sve if t["oznaka"] in REDOSLIJED and t["x1"] >= LIJEVA_GRANICA * sirina]
    if len(lijeve) < 3:
        return None
    med_x = float(np.median([t["x1"] for t in lijeve]))
    h = float(np.median([t["h"] for t in lijeve]))
    lijeve = [t for t in lijeve if abs(t["x1"] - med_x) <= 1.5 * h]
    jedinstvene = {}
    for t in lijeve:                       # po oznaci ostavi onu najbližu stupcu
        o = t["oznaka"]
        if o not in jedinstvene or abs(t["x1"] - med_x) < abs(jedinstvene[o]["x1"] - med_x):
            jedinstvene[o] = t
    if len(jedinstvene) < 3:
        return None

    par = sorted((REDOSLIJED[o], t["cy"]) for o, t in jedinstvene.items() if t["conf"] >= 0.15)
    # robusno poravnanje: dok se neka oznaka ne uklapa u ravnomjerne retke, odbaci je
    # (OCR zna pročitati npr. P.1 kao P.4, što bi pomaknulo cijelu tablicu)
    while len(par) >= 3:
        idx = np.array([p[0] for p in par], float)
        ys = np.array([p[1] for p in par], float)
        nagib, odsjecak = np.polyfit(idx, ys, 1)
        korak = abs(nagib)
        ostatak = np.abs(ys - (nagib * idx + odsjecak))
        if korak >= 5 and ostatak.max() <= 0.35 * korak:
            break
        par.pop(int(ostatak.argmax()))
    else:
        return None
    jedinstvene = {o: t for o, t in jedinstvene.items()
                   if any(REDOSLIJED[o] == i and abs(t["cy"] - y) < 1 for i, y in par)}

    def y_retka(i):
        if idx.min() <= i <= idx.max():
            return float(np.interp(i, idx, ys))
        return float(nagib * i + odsjecak)

    x2_lijevi = float(np.median([t["x2"] for t in jedinstvene.values()]))
    drugi = [t for t in sve if t["oznaka"] in DRUGI_STUPAC and t["x1"] > x2_lijevi + 3 * h
             and t["x1"] < LIJEVA_GRANICA * sirina + sirina * 0.55]
    col2_x1 = float(np.median([t["x1"] for t in drugi])) if drugi else None
    col2_x2 = float(np.median([t["x2"] for t in drugi])) if drugi else None

    redovi_y = {i: y_retka(i) for i in range(19)}

    def najblizi_redak(t):
        return min(redovi_y, key=lambda i: abs(redovi_y[i] - t["cy"]))

    def red(i, od_x, do_x=None):
        """Riječi koje pripadaju retku i (najbliži redak), zdesna od od_x, bez
        riječi koje su preskočile veliki razmak (to je već drugi dio tablice)."""
        r = [t for t in sve if najblizi_redak(t) == i and t["x1"] >= od_x
             and t["conf"] >= 0.2 and t["oznaka"] not in OZNAKE
             and (do_x is None or t["x1"] < do_x)]
        r.sort(key=lambda t: t["x1"])
        izlaz, zadnji = [], od_x
        for t in r:
            if t["x1"] - zadnji > 0.10 * sirina:
                break
            izlaz.append(t)
            zadnji = t["x2"]
        return izlaz

    rezultat = {}
    for polje, (i, dva) in GEO_POLJA.items():
        dijelovi = red(i, x2_lijevi + 0.2 * h, (col2_x1 - 0.3 * h) if (dva and col2_x1) else None)
        rezultat[polje] = ocisti(polje, " ".join(t["text"] for t in dijelovi))
    if col2_x2:
        rezultat["snaga_kw"] = ocisti("snaga_kw", " ".join(
            t["text"] for t in red(11, col2_x2 - 0.2 * h)))
    return rezultat


def broj_oznaka(tokeni: list) -> int:
    return sum(1 for t in tokeni for p in razdvoji(dict(t)) if norm_oznaka(p["text"]) in OZNAKE)


def ekstrahiraj(putanja_slike: str, vrati_rotaciju: bool = False):
    """Proba 4 rotacije (dozvola se često slika okrenuta) i uzima onu u kojoj
    prepozna najviše oznaka polja."""
    slika = ucitaj_sliku(putanja_slike)
    najbolji = None
    for rot in (0, 90, 270, 180):
        tokeni, sirina = ocr_tokeni(slika, rotacija=rot)
        n = broj_oznaka(tokeni)
        if najbolji is None or n > najbolji[0]:
            najbolji = (n, rot, tokeni, sirina)
        if n >= 10:      # dovoljno oznaka: ostale rotacije nisu potrebne
            break
    _, rot, tokeni, sirina = najbolji
    po_oznakama = izvuci_polja(tokeni, sirina)
    geometrija = izvuci_polja_geometrija(tokeni, sirina) or {}
    # geometrija ima prednost gdje je našla vrijednost, a (14) tip/model samo preko oznake
    rezultat = {k: (geometrija.get(k) or v) for k, v in po_oznakama.items()}
    return (rezultat, rot) if vrati_rotaciju else rezultat
