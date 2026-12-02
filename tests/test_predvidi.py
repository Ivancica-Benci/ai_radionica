"""Smisao prijedloga modela:  python tests/test_predvidi.py  (traži naučene modele u models/)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import predvidi

assert predvidi.modeli_dostupni(), "pokreni: python src/ml_racuni.py"
p = {k: v for k, _, v in predvidi.predlozi_dijelove("RENAULT", 150, 11, ["S01", "S02"], najvise=14)}
prvi = sorted(p, key=p.get, reverse=True)[:5]
assert "DS01" in prvi and "DS02" in prvi, p                      # servis s uljem: filter ulja i kabine među prvih 5
assert p["DS01"] > p["DM01"], p                                  # razvod je manje vjerojatan od filtera ulja
r = {k: v for k, _, v in predvidi.predlozi_dijelove("RENAULT", 150, 6, ["S01", "M06"], najvise=14)}
assert r["DM01"] > p["DM01"], (r, p)                              # uz rad "remen razvoda" raste vjerojatnost seta razvoda
print("OK: prijedlozi dijelova imaju smisla", {k: p[k] for k in ("DS01", "DS02", "DM01")}, "| razvod uz M06:", r["DM01"], "| sati:", predvidi.predlozi_sate("RENAULT", 150, 11, ["S01", "S02"]))
