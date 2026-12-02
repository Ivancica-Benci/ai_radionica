"""Test logike čitanja po oznakama na SIMULIRANOM OCR izlazu (položaji su otprilike
preuzeti s prave fotografije). Pokretanje:  python tests/test_izvuci_polja.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from ocr_po_poljima import izvuci_polja


def tok(text, x1, x2, cy, conf=0.9):
    return {"text": text, "conf": conf, "x1": x1, "x2": x2,
            "y1": cy - 15, "y2": cy + 15, "cy": cy, "h": 30}


tokeni = [
    tok("Kazalo", 110, 200, 140, 0.2), tok("D.1", 130, 170, 245, 0.2),   # mutna legenda
    tok("J", 760, 790, 165), tok("M1", 820, 860, 165),
    tok("D.1", 760, 805, 212), tok("VOLKSWAGEN", 825, 1020, 212),
    tok("D.2", 760, 805, 260), tok("A1", 825, 860, 260),
    tok("D.3", 760, 805, 307), tok("T-ROC", 825, 920, 307),
    tok("E", 765, 785, 355), tok("WVGZZZ1TEST000001", 825, 1155, 355),
    tok("B", 765, 785, 497), tok("09.05.2022", 825, 1020, 497),
    tok("(4)", 1060, 1090, 493), tok("30.10.2026", 1120, 1300, 493),
    tok("P.1", 765, 805, 682), tok("1968", 830, 890, 682),
    tok("P.2", 1060, 1100, 682), tok("110", 1130, 1190, 677),
    tok("P.3", 765, 805, 724), tok("Diesel", 830, 945, 724),
    tok("U.1", 1370, 1410, 180), tok("76,00", 1430, 1510, 177),
    tok("(14)", 1385, 1430, 487), tok("T-ROC, 2.0", 1470, 1600, 487),
]

r = izvuci_polja(tokeni, 2000)
ocekivano = {"marka": "VOLKSWAGEN", "model": "T-ROC", "vin": "WVGZZZ1TEST000001",
             "datum_b": "09.05.2022", "obujam_cm3": "1968", "snaga_kw": "110",
             "gorivo": "Diesel", "tip_model": "T-ROC, 2.0"}
for k, v in ocekivano.items():
    assert r[k] == v, f"{k}: dobiveno {r[k]!r}, očekivano {v!r}"

# oznaka i vrijednost spojene u jedan okvir
r2 = izvuci_polja([tok("D.1 VOLKSWAGEN", 760, 1020, 212)], 2000)
assert r2["marka"] == "VOLKSWAGEN", r2
print("OK: svi testovi prošli", r)
