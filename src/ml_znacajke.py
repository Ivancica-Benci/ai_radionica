"""Zajedničke značajke za modele nad računima (marka, kilometri, mjesec, planirani radovi)."""
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ALIAS_MARKE = {"VOLKSWAGEN": "VW", "MERCEDES-BENZ": "MERCEDES", "CITROËN": "CITROEN", "ŠKODA": "SKODA"}


def normaliziraj_marku(m: str) -> str:
    m = (m or "").strip().upper()
    return ALIAS_MARKE.get(m, m) or "NEPOZNATO"


def lista(s) -> list:
    return [x for x in str(s).split(",") if x and x != "nan"] if pd.notna(s) else []


def napravi_X(df: pd.DataFrame, rad_kodovi=None) -> pd.DataFrame:
    """Značajke: marka, km (tisuće), mjesec + (neobavezno) 0/1 stupac za svaki planirani rad."""
    X = pd.DataFrame({
        "marka": df["marka"].map(normaliziraj_marku),
        "km_tisuce": pd.to_numeric(df["km_tisuce"], errors="coerce"),
        "mjesec_br": df["mjesec"].str[5:7].astype(int) if "mjesec" in df else 0,
    })
    for k in rad_kodovi or []:
        X["rad_" + k] = df["rad_sifre"].map(lambda s, k=k: int(k in lista(s)))
    return X.reset_index(drop=True)


def predobrada(rad_kodovi=None) -> ColumnTransformer:
    dijelovi = [
        ("marka", OneHotEncoder(handle_unknown="ignore", min_frequency=8), ["marka"]),
        ("num", Pipeline([("imp", SimpleImputer(strategy="median", add_indicator=True)),
                          ("sk", StandardScaler())]), ["km_tisuce", "mjesec_br"]),
    ]
    if rad_kodovi:
        dijelovi.append(("rad", "passthrough", ["rad_" + k for k in rad_kodovi]))
    return ColumnTransformer(dijelovi)


def multi_hot(df: pd.DataFrame, stupac: str, kodovi) -> pd.DataFrame:
    return pd.DataFrame({k: df[stupac].map(lambda s, k=k: int(k in lista(s))) for k in kodovi}).reset_index(drop=True)
