"""Točnost po polju: usporedba predikcija s ručno upisanim točnim vrijednostima.
Primjer:  python src/evaluate_registration.py results/predikcije_ocr.csv
"""
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent


def citaj_oznake(putanja):
    """Tablica s točnim vrijednostima: radi i kad je spremljena iz Excela (; i hrvatska slova)."""
    for enc in ("utf-8-sig", "cp1250"):
        try:
            return pd.read_csv(putanja, dtype=str, sep=None, engine="python", encoding=enc).fillna("")
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Ne mogu pročitati {putanja}")



def norm(x):
    return re.sub(r"[\s\-\.]", "", str(x)).upper() if pd.notna(x) else ""


truth = citaj_oznake(ROOT / "data/ground_truth/dozvole_oznake.csv")
pred = pd.read_csv(sys.argv[1], dtype=str).fillna("")
m = truth.merge(pred, on="slika", suffixes=("_tocno", "_pred"))
m = m[m["vin_tocno"] != ""]  # samo označene slike

polja = [c[:-6] for c in m.columns if c.endswith("_tocno")]
rez = []
for p in polja:
    if p + "_pred" not in m.columns:
        continue
    ozn = m[m[p + "_tocno"].map(norm) != ""]          # samo slike na kojima je to polje upisano
    if ozn.empty:
        continue
    tocno = (ozn[p + "_tocno"].map(norm) == ozn[p + "_pred"].map(norm)).mean()
    rez.append({"polje": p, "upisano_slika": len(ozn), "tocnost": round(tocno, 3)})
tab = pd.DataFrame(rez)
print(f"Broj označenih slika: {len(m)}")
print(tab.to_string(index=False))
tab.to_csv(ROOT / "results" / (Path(sys.argv[1]).stem + "_tocnost.csv"), index=False)
