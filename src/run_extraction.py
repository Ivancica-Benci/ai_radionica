"""Pokreni ekstrakciju nad svim slikama u data/images/dozvole i spremi predikcije.
  python src/run_extraction.py --method A     (OCR cijele slike + pravila)
  python src/run_extraction.py --method B     (OCR po oznakama polja)
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

POLJA = ["vin", "marka", "model", "tip_model", "gorivo", "snaga_kw", "obujam_cm3", "datum_b"]

ap = argparse.ArgumentParser()
ap.add_argument("--method", choices=["A", "B"], required=True)
args = ap.parse_args()

if args.method == "A":
    from ocr_baseline import ekstrahiraj
else:
    from ocr_po_poljima import ekstrahiraj

redovi = []
for slika in sorted((ROOT / "data/images/dozvole").glob("*")):
    if slika.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
        continue
    print("Obrađujem", slika.name)
    rez = ekstrahiraj(str(slika))
    redovi.append({"slika": slika.name, **{p: rez.get(p, "") for p in POLJA}})

out = ROOT / "results" / f"predikcije_{args.method}.csv"
pd.DataFrame(redovi).to_csv(out, index=False)
print("Spremljeno:", out)
