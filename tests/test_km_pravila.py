"""Pravila za izbor ukupnih kilometara, bez OCR-a (simulirani izlazi stvarnih zaslona).
   python tests/test_km_pravila.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from km_citac import kandidati_iz_tokena


def red(tekst, cy):
    x = 0
    out = []
    for r in tekst.split():
        out.append({"text": r, "conf": .9, "x1": x, "x2": x + 40, "y1": cy - 15, "y2": cy + 15, "cy": cy, "h": 30})
        x += 50
    return out


def najbolji(*redovi):
    tok = [t for i, r in enumerate(redovi) for t in red(r, 100 * (i + 1))]
    return max(kandidati_iz_tokena(tok), key=lambda x: (x[1], x[0]))[0]


assert najbolji("3429 19 Km", "1890.9 Km") == 342919          # LCD s razmakom, dnevni km s decimalom
assert najbolji("308.6", "458211") == 458211                   # dnevni uz decimalu
assert najbolji("12:43 5 °C", "293", "81235 km") == 81235      # sat, temperatura, doseg
assert najbolji("12 °C", "138049", "6.8", "l/100km", "9:27") == 138049
assert najbolji("133998km", "0 km/h") == 133998
print("OK: pravila za kilometre prolaze na 5 simuliranih zaslona")
