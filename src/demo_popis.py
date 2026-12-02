"""Popis stranaka s brojem telefona i njihovim vozilima, za demonstraciju i snimanje videa.

  python src/demo_popis.py

Izlaz: results/demo_stranke.csv (otvara se u Excelu). Sadrži OSOBNE podatke (ime, telefon, registracija),
zato je u .gitignore i NE ide na GitHub. Najprije su stranke čija vozila imaju najviše povijesti, jer se na
njima u aplikaciji najbolje vidi povijest vozila, zadnji posjet i prijedlog dijelova.
"""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import db

UPIT = """
SELECT s.ime_prezime AS stranka, s.telefon, v.registracija, v.marka, v.model,
       COUNT(n.id) AS naloga_u_povijesti, MAX(n.planirani_datum) AS zadnji_posjet, MAX(n.km) AS zadnji_km
FROM stranka s
JOIN vozilo v ON v.stranka_id = s.id
LEFT JOIN nalog n ON n.vozilo_id = v.id
WHERE s.telefon IS NOT NULL AND TRIM(s.telefon) <> ''
GROUP BY v.id
ORDER BY naloga_u_povijesti DESC, zadnji_posjet DESC
"""


def main():
    with db.connect() as c:
        df = pd.read_sql_query(UPIT, c)
    izlaz = ROOT / "results" / "demo_stranke.csv"
    izlaz.parent.mkdir(exist_ok=True)
    df.to_csv(izlaz, index=False, sep=";", encoding="utf-8-sig")
    print(f"Stranaka s telefonom i vozilom: {df.telefon.nunique()} | vozila: {len(df)} | "
          f"vozila s barem 3 naloga povijesti: {(df.naloga_u_povijesti >= 3).sum()} -> {izlaz}")


if __name__ == "__main__":
    main()
