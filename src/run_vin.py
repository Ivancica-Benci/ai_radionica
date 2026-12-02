"""Vrednovanje VIN-a: koliko često se fotografija upari s ispravnim vozilom iz popisa termina.
Točni VIN-ovi: data/ground_truth/vin_oznake.csv (slika, vin). Popis termina = svi VIN-ovi iz te datoteke
(simulacija dana s više vozila).   python src/run_vin.py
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
from vin_citac import sirovi_nizovi, uskladi_s_terminima

istina = citaj_oznake(ROOT / "data/ground_truth/vin_oznake.csv")
istina = istina[istina["vin"] != ""]
termini = list(istina["vin"])
redovi = []
for _, r in istina.iterrows():
    putanja = ROOT / "data/images/vin" / r["slika"]
    if not putanja.exists():
        print("Nema slike:", putanja.name)
        continue
    vin, slicnost, razlika = uskladi_s_terminima(sirovi_nizovi(str(putanja)), termini)
    redovi.append({"slika": r["slika"], "istina": r["vin"], "uparen": vin, "slicnost": slicnost,
                   "ispravno": vin == r["vin"], "krivo_upareno": vin is not None and vin != r["vin"]})
    print(redovi[-1])
d = pd.DataFrame(redovi)
d.to_csv(ROOT / "results/vin_rezultati.csv", index=False)
print(f"\nSlika: {len(d)} | ispravno upareno: {d['ispravno'].mean():.0%} | KRIVO upareno: {d['krivo_upareno'].mean():.0%}")
