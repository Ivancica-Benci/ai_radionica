"""Vrednovanje čitanja kilometara: A (baseline) naspram B (regije + pravila + glasanje).
Slike: data/images/kilometri/   Točne vrijednosti: data/ground_truth/kilometri_oznake.csv
  python src/run_km.py
"""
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

sys.path.insert(0, str(ROOT / "src"))
from km_citac import baseline_A, citaj_km

istina = citaj_oznake(ROOT / "data/ground_truth/kilometri_oznake.csv")
istina = istina[istina["km"] != ""]
redovi = []
for _, r in istina.iterrows():
    putanja = ROOT / "data/images/kilometri" / r["slika"]
    if not putanja.exists():
        print("Nema slike:", putanja.name)
        continue
    a = baseline_A(str(putanja))
    b, pouzdanost, _ = citaj_km(str(putanja))
    redovi.append({"slika": r["slika"], "tip_zaslona": r.get("tip_zaslona", ""), "istina": int("".join(z for z in r["km"] if z.isdigit())),
                   "A": a, "B": b, "B_pouzdanost": pouzdanost})
    print(redovi[-1])
d = pd.DataFrame(redovi)
d.to_csv(ROOT / "results/km_rezultati.csv", index=False)
print(f"\nSlika: {len(d)} | A točno: {(d['A'] == d['istina']).mean():.0%} | B točno: {(d['B'] == d['istina']).mean():.0%}")
