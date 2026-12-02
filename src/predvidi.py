"""Prijedlozi za aplikaciju: dijelovi i sati iz planiranih radova (modeli iz src/ml_racuni.py)."""
from pathlib import Path

import joblib
import pandas as pd

from ml_znacajke import napravi_X

MOD = Path(__file__).resolve().parent.parent / "models"
_cache = {}


def _ucitaj(ime):
    if ime not in _cache:
        f = MOD / ime
        _cache[ime] = joblib.load(f) if f.exists() else None
    return _cache[ime]


def modeli_dostupni() -> bool:
    return _ucitaj("dijelovi_model.joblib") is not None


def _red(marka, km_tisuce, mjesec_br, radovi):
    return pd.DataFrame([{"marka": marka or "NEPOZNATO", "km_tisuce": km_tisuce,
                          "mjesec": f"2026-{int(mjesec_br):02d}", "rad_sifre": ",".join(radovi)}])


def predlozi_dijelove(marka, km_tisuce, mjesec_br, radovi_sifre, najvise=6):
    """Vraća [(šifra, naziv grupe, vjerojatnost)] poredano od najvjerojatnijeg. Prazno ako modeli nisu učeni."""
    m = _ucitaj("dijelovi_model.joblib")
    if m is None:
        return []
    X = napravi_X(_red(marka, km_tisuce, mjesec_br, radovi_sifre), m["rad_kodovi"])
    Z = m["model"].named_steps["pre"].transform(X)
    p = [e.predict_proba(Z)[0, 1] if len(e.classes_) == 2 else 0.0 for e in m["model"].named_steps["clf"].estimators_]
    rez = sorted(zip(m["kodovi"], [m["nazivi"].get(k, k) for k in m["kodovi"]], p), key=lambda x: -x[2])
    return [(k, n, round(float(v), 2)) for k, n, v in rez[:najvise]]


def predlozi_sate(marka, km_tisuce, mjesec_br, radovi_sifre):
    """Procjena naplaćenih sati (orijentacijski; vlasnik i dalje odlučuje)."""
    m = _ucitaj("sati_model.joblib")
    if m is None:
        return None
    X = napravi_X(_red(marka, km_tisuce, mjesec_br, radovi_sifre), m["rad_kodovi"])
    return round(float(m["model"].predict(X)[0]), 2)
