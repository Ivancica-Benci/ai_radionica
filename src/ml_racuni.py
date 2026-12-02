"""Strojno učenje nad anonimiziranim izlaznim računima radionice.

  python src/ml_racuni.py

Zadaci (vremenska podjela: trening do kolovoza 2026., test od rujna do studenog 2026.):
  A. DIJELOVI iz konteksta vozila: marka + kilometri + mjesec -> koje grupe dijelova će vjerojatno trebati
     (npr. razvod na određenim kilometrima). Pokazuje što se zna i BEZ opisa posla.
  B. DIJELOVI iz konteksta vozila + planiranih radova (kakve vlasnik upiše pri zakazivanju).
  C. SATI: planirani radovi + marka + km -> naplaćeni sati.
Svaki zadatak se uspoređuje s jednostavnim pravilom (baseline). Rezultati u results/, modeli u models/.

USPOREDBA KOLIČINE PODATAKA: sve se mjeri na ISTOM testu (rujan-studeni 2026.):
  1. trening samo na 2026. (siječanj - kolovoz)                   -> results/*_samo_2026.csv
  2. trening na svim godinama, ALI isti ulazi i iste grupe dijelova kao u 1.
     (pošteno: isti zadatak, samo više podataka)                   -> results/*_isti_cilj.csv
  3. trening na svim godinama, sve dovoljno česte grupe dijelova
     (više grupa = teži zadatak, ali korisnije u aplikaciji)       -> results/ml_*.csv, modeli u models/
Sažetak: results/ml_usporedba_kolicine.csv
Model za sate koji ide u aplikaciju bira se po pogrešci na VALIDACIJI (srpanj-kolovoz 2026.), ne na testu.

NAPOMENA: opisi radova od rujna su znatno kraći ("servis vozila na ... km") pa se oznake radova iz teksta
pomiču kroz vrijeme; zato je test na najnovijim mjesecima realna provjera za buduću uporabu.
"""
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import GradientBoostingRegressor, RandomForestClassifier, RandomForestRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import average_precision_score, f1_score, mean_absolute_error, precision_score, r2_score, recall_score, roc_auc_score
from sklearn.multioutput import MultiOutputClassifier
from sklearn.pipeline import Pipeline

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ml_znacajke import lista, multi_hot, napravi_X, predobrada

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
RES, MOD = ROOT / "results", ROOT / "models"
RES.mkdir(exist_ok=True)
MOD.mkdir(exist_ok=True)
SEED = 42
KRAJ_TRENINGA, KRAJ_VALIDACIJE = "2026-08", "2026-06"   # trening <= 2026-08; za prag: validacija 2026-07..08
MIN_POZITIVNIH = 25
PRAGOVI = [0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6]


def sifre_naziva():
    r = pd.read_csv(ROOT / "config" / "sifrarnik_radova.csv").set_index("sifra")["naziv"].to_dict()
    r.update(pd.read_csv(ROOT / "config" / "sifrarnik_dijelova.csv").set_index("sifra")["grupa_dijelova"].to_dict())
    return r


def vjerojatnosti(model, X):
    """MultiOutputClassifier -> matrica P(oznaka=1)."""
    Z = model.named_steps["pre"].transform(X)
    return np.column_stack([e.predict_proba(Z)[:, 1] if len(e.classes_) == 2 else np.zeros(len(X))
                            for e in model.named_steps["clf"].estimators_])


def izaberi_prag(P, Y):
    return max(PRAGOVI, key=lambda t: f1_score(Y, (P >= t).astype(int), average="micro", zero_division=0))


def metrike_po_oznaci(P, Y, kodovi, naziv_modela, prag, nazivi):
    redovi = []
    for j, k in enumerate(kodovi):
        pos = int(Y[:, j].sum())
        redak = {"model": naziv_modela, "sifra": k, "naziv": nazivi.get(k, k), "test_pozitivnih": pos,
                 "prevalencija_test": round(Y[:, j].mean(), 3)}
        if 3 <= pos < len(Y) - 3:
            redak["AUC"] = round(roc_auc_score(Y[:, j], P[:, j]), 3)
            redak["AP"] = round(average_precision_score(Y[:, j], P[:, j]), 3)
        pred = (P[:, j] >= prag).astype(int)
        redak["precision"] = round(precision_score(Y[:, j], pred, zero_division=0), 3)
        redak["recall"] = round(recall_score(Y[:, j], pred, zero_division=0), 3)
        redak["F1"] = round(f1_score(Y[:, j], pred, zero_division=0), 3)
        redovi.append(redak)
    return redovi


def rang_metrike(P, Y, ks=(3, 5)):
    """Kvaliteta rang-liste prijedloga (kako ih aplikacija prikazuje): koliko pravih dijelova je među prvih k."""
    maska = Y.sum(1) > 0
    P, Y = P[maska], Y[maska]
    poredak = np.argsort(-P, axis=1, kind="stable")
    rez = {}
    for k in ks:
        pogoci = np.take_along_axis(Y, poredak[:, :k], axis=1).sum(1)
        rez[f"precision@{k}"] = round(float((pogoci / k).mean()), 3)
        rez[f"recall@{k}"] = round(float((pogoci / Y.sum(1)).mean()), 3)
    rez["MAP"] = round(float(np.mean([average_precision_score(Y[i], P[i]) for i in range(len(Y))])), 3)
    return rez


def sazetak(P, Y, prag, naziv_modela, zadatak):
    pred = (P >= prag).astype(int)
    pokriveno = np.mean([(pred[i][Y[i] == 1] == 1).all() for i in range(len(Y))])
    return {"zadatak": zadatak, "model": naziv_modela, "prag": prag,
            "micro_precision": round(precision_score(Y, pred, average="micro", zero_division=0), 3),
            "micro_recall": round(recall_score(Y, pred, average="micro", zero_division=0), 3),
            "micro_F1": round(f1_score(Y, pred, average="micro", zero_division=0), 3),
            "macro_F1": round(f1_score(Y, pred, average="macro", zero_division=0), 3),
            "racuna_potpuno_pokrivenih": round(float(pokriveno), 3),
            "prosjecno_visak_po_racunu": round(float((pred * (1 - Y)).sum(1).mean()), 2), **rang_metrike(P, Y)}


def cooccurrence_baseline(train, kodovi_ulaz, kodovi_izlaz, ulaz_stupac, izlaz_stupac):
    """P(izlaz | ulaz) iz treninga; predviđanje = najveća vjerojatnost među ulazima računa."""
    A = multi_hot(train, ulaz_stupac, kodovi_ulaz).values
    B = multi_hot(train, izlaz_stupac, kodovi_izlaz).values
    M = np.zeros((len(kodovi_ulaz), len(kodovi_izlaz)))
    for i in range(len(kodovi_ulaz)):
        n = A[:, i].sum()
        if n >= 3:
            M[i] = B[A[:, i] == 1].mean(0)
    prior = B.mean(0)

    def predvidi(df):
        A2 = multi_hot(df, ulaz_stupac, kodovi_ulaz).values
        out = np.tile(prior, (len(df), 1))
        for r in range(len(df)):
            idx = np.where(A2[r] == 1)[0]
            if len(idx):
                out[r] = M[idx].max(0)
        return out
    return predvidi


def trening_klasifikacija(Xtr, Ytr, rad_kodovi, vrsta):
    clf = (MultiOutputClassifier(LogisticRegression(max_iter=3000, C=0.5)) if vrsta == "logreg"
           else MultiOutputClassifier(RandomForestClassifier(n_estimators=200, min_samples_leaf=5, max_depth=10, random_state=SEED, n_jobs=-1)))
    return Pipeline([("pre", predobrada(rad_kodovi)), ("clf", clf)]).fit(Xtr, Ytr)


def klasifikacija(df, train, val_train, val, test, kodovi, rad_kodovi, izlaz_stupac, zadatak, nazivi, ulaz_baseline=None):
    Ytr_v, Yval = multi_hot(val_train, izlaz_stupac, kodovi).values, multi_hot(val, izlaz_stupac, kodovi).values
    Ytr, Yte = multi_hot(train, izlaz_stupac, kodovi).values, multi_hot(test, izlaz_stupac, kodovi).values
    sazeci, po_oznaci, modeli_final = [], [], {}

    # baseline 1: prior (uvijek isti skup)
    prior_v = np.tile(Ytr_v.mean(0), (len(val), 1))
    prag = izaberi_prag(prior_v, Yval)
    P = np.tile(Ytr.mean(0), (len(test), 1))
    sazeci.append(sazetak(P, Yte, prag, "baseline: najčešće grupe (isto za sve)", zadatak))
    po_oznaci += metrike_po_oznaci(P, Yte, kodovi, "baseline: najčešće", prag, nazivi)

    # baseline 2: koincidencija radovi -> dijelovi (samo kad postoji ulaz)
    if ulaz_baseline:
        kod_u = ulaz_baseline
        b_v = cooccurrence_baseline(val_train, kod_u, kodovi, "rad_sifre", izlaz_stupac)
        prag = izaberi_prag(b_v(val), Yval)
        b = cooccurrence_baseline(train, kod_u, kodovi, "rad_sifre", izlaz_stupac)
        P = b(test)
        sazeci.append(sazetak(P, Yte, prag, "baseline: pravilo rad -> dijelovi", zadatak))
        po_oznaci += metrike_po_oznaci(P, Yte, kodovi, "baseline: pravilo", prag, nazivi)

    for vrsta, ime in [("logreg", "ML: logistička regresija"), ("rf", "ML: random forest")]:
        Xtr_v, Xval = napravi_X(val_train, rad_kodovi), napravi_X(val, rad_kodovi)
        m_v = trening_klasifikacija(Xtr_v, Ytr_v, rad_kodovi, vrsta)
        prag = izaberi_prag(vjerojatnosti(m_v, Xval), Yval)
        m = trening_klasifikacija(napravi_X(train, rad_kodovi), Ytr, rad_kodovi, vrsta)
        P = vjerojatnosti(m, napravi_X(test, rad_kodovi))
        sazeci.append(sazetak(P, Yte, prag, ime, zadatak))
        po_oznaci += metrike_po_oznaci(P, Yte, kodovi, ime, prag, nazivi)
        modeli_final[vrsta] = (m, prag)
    return sazeci, po_oznaci, modeli_final


def main(od=None, sufiks="", spremi=True, kodovi=None):
    df = pd.read_csv(ROOT / "data" / "anon" / "racuni_anon.csv")
    if od:
        df = df[df.mjesec >= od].reset_index(drop=True)
    nazivi = sifre_naziva()
    train = df[df.mjesec <= KRAJ_TRENINGA].reset_index(drop=True)
    test = df[df.mjesec > KRAJ_TRENINGA].reset_index(drop=True)
    val_train = train[train.mjesec <= KRAJ_VALIDACIJE].reset_index(drop=True)
    val = train[train.mjesec > KRAJ_VALIDACIJE].reset_index(drop=True)
    print(f"[{sufiks or 'svi podaci'}] Računa: trening {len(train)} (od {train.mjesec.min()} do {KRAJ_TRENINGA}), test {len(test)}; za prag: {len(val_train)} / {len(val)}")

    def cesti(stupac, minimum=MIN_POZITIVNIH, iskljuci=()):
        brojac = pd.Series([k for s in train[stupac] for k in lista(s)]).value_counts()
        return [k for k, n in brojac.items() if n >= minimum and k not in iskljuci]

    if kodovi:                                           # zadani ulazi i cilj (za poštenu usporedbu)
        rad_kodovi, dio_kodovi = kodovi
    else:
        rad_kodovi = cesti("rad_sifre")                  # S01 ("servis") je glavni signal, pa ostaje
        dio_kodovi = cesti("dio_grupe")
    print("Radova (ulaz):", len(rad_kodovi), "| grupa dijelova (cilj):", len(dio_kodovi))

    # A. dijelovi iz konteksta vozila (bez opisa posla)
    s1, o1, m1 = klasifikacija(df, train, val_train, val, test, dio_kodovi, [], "dio_grupe", "A dijelovi iz vozila", nazivi)
    # B. dijelovi iz vozila + planiranih radova
    s2, o2, m2 = klasifikacija(df, train, val_train, val, test, dio_kodovi, rad_kodovi, "dio_grupe", "B dijelovi iz radova+vozila",
                               nazivi, ulaz_baseline=rad_kodovi)
    sazetak_df = pd.DataFrame(s1 + s2)
    sazetak_df.to_csv(RES / f"ml_sazetak{sufiks}.csv", index=False)
    pd.DataFrame(o1).to_csv(RES / f"ml_dijelovi_iz_vozila_po_oznaci{sufiks}.csv", index=False)
    pd.DataFrame(o2).to_csv(RES / f"ml_dijelovi_po_oznaci{sufiks}.csv", index=False)
    pd.set_option("display.width", 250)
    print("\n", sazetak_df[["zadatak", "model", "prag", "micro_F1", "macro_F1", "precision@3", "recall@3", "precision@5", "recall@5", "MAP"]].to_string(index=False))

    # 3. SATI (regresija)
    Xtr, Xte = napravi_X(train, rad_kodovi), napravi_X(test, rad_kodovi)
    ytr, yte = train.naplaceni_sati.values, test.naplaceni_sati.values
    rez = []
    for ime, pred in [("baseline: medijan treninga", np.full(len(test), np.median(ytr)))]:
        rez.append({"model": ime, "MAE_sati": round(mean_absolute_error(yte, pred), 3), "R2": round(r2_score(yte, pred), 3)})
    regresori = {"ML: ridge regresija": Ridge(alpha=3.0),
                 "ML: gradient boosting": GradientBoostingRegressor(random_state=SEED, n_estimators=200, max_depth=3, learning_rate=0.05, subsample=0.8, loss="absolute_error"),
                 "ML: random forest": RandomForestRegressor(n_estimators=300, min_samples_leaf=3, random_state=SEED, n_jobs=-1)}
    Xvt, Xv = napravi_X(val_train, rad_kodovi), napravi_X(val, rad_kodovi)
    for ime, reg in regresori.items():
        mv = Pipeline([("pre", predobrada(rad_kodovi)), ("reg", clone(reg))]).fit(Xvt, val_train.naplaceni_sati.values)
        mae_val = mean_absolute_error(val.naplaceni_sati.values, mv.predict(Xv))
        m = Pipeline([("pre", predobrada(rad_kodovi)), ("reg", clone(reg))]).fit(Xtr, ytr)
        pred = m.predict(Xte)
        rez.append({"model": ime, "MAE_sati": round(mean_absolute_error(yte, pred), 3), "R2": round(r2_score(yte, pred), 3),
                    "MAE_validacija": round(mae_val, 3)})
    najbolji_sati = min((r for r in rez if "MAE_validacija" in r), key=lambda r: r["MAE_validacija"])["model"]
    for r in rez:
        r["za_aplikaciju"] = r["model"] == najbolji_sati
    pd.DataFrame(rez).to_csv(RES / f"ml_sati{sufiks}.csv", index=False)
    print("\nSATI (naplaćeni):\n", pd.DataFrame(rez).to_string(index=False))

    rez_df = pd.DataFrame(rez)
    if not spremi:
        return sazetak_df, rez_df, len(train), len(test), (rad_kodovi, dio_kodovi)

    # spremi modele za demonstraciju (treniraj ponovno na SVIM podacima)
    Xall_rad = napravi_X(df, rad_kodovi)
    Yd = multi_hot(df, "dio_grupe", dio_kodovi).values
    prag_d, prag_k = m2["rf"][1], m1["rf"][1]
    joblib.dump({"model": trening_klasifikacija(Xall_rad, Yd, rad_kodovi, "rf"), "kodovi": dio_kodovi, "rad_kodovi": rad_kodovi,
                 "prag": prag_d, "nazivi": nazivi}, MOD / "dijelovi_model.joblib", compress=3)
    joblib.dump({"model": trening_klasifikacija(napravi_X(df, []), Yd, [], "rf"), "kodovi": dio_kodovi, "rad_kodovi": [],
                 "prag": prag_k, "nazivi": nazivi}, MOD / "dijelovi_iz_vozila_model.joblib", compress=3)
    joblib.dump({"model": Pipeline([("pre", predobrada(rad_kodovi)), ("reg", clone(regresori[najbolji_sati]))]
                                   ).fit(Xall_rad, df.naplaceni_sati.values), "rad_kodovi": rad_kodovi, "vrsta": najbolji_sati},
                MOD / "sati_model.joblib", compress=3)
    print("Model sati u aplikaciji:", najbolji_sati, "(odabran po validaciji)")

    # grafikon F1: baseline naspram ML
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(1, 2, figsize=(11, 4))
        for a, z in zip(ax, ["A dijelovi iz vozila", "B dijelovi iz radova+vozila"]):
            d = sazetak_df[sazetak_df.zadatak == z]
            a.barh(d.model, d.MAP, color=["#999" if m.startswith("baseline") else "#2a7" for m in d.model])
            a.set_title(f"{z}: MAP (test rujan-studeni 2026.)", fontsize=9); a.set_xlim(0, 1)
        plt.tight_layout(); plt.savefig(RES / "ml_f1_usporedba.png", dpi=130)
    except Exception as e:
        print("Grafikon preskočen:", e)
    return sazetak_df, rez_df, len(train), len(test), (rad_kodovi, dio_kodovi)


def usporedba():
    """Isti test (rujan-studeni 2026.), tri treninga: samo 2026. / sve godine isti cilj / sve godine svi dijelovi."""
    redovi = []

    def red(naziv, saz, sati, n_tr, n_te, kod):
        b = saz[saz.zadatak == "B dijelovi iz radova+vozila"].set_index("model")["MAP"]
        a = saz[saz.zadatak == "A dijelovi iz vozila"].set_index("model")["MAP"]
        m = sati.set_index("model")["MAE_sati"]
        odabran = sati.loc[sati.za_aplikaciju == True, "model"]
        redovi.append({"trening": naziv, "racuna_trening": n_tr, "racuna_test": n_te,
                       "radova_ulaz": len(kod[0]), "grupa_dijelova_cilj": len(kod[1]),
                       "MAP_najcesce": b.get("baseline: najčešće grupe (isto za sve)"),
                       "MAP_pravilo": b.get("baseline: pravilo rad -> dijelovi"),
                       "MAP_logisticka": b.get("ML: logistička regresija"),
                       "MAP_random_forest": b.get("ML: random forest"),
                       "MAP_samo_vozilo_rf": a.get("ML: random forest"),
                       "MAE_sati_medijan": m.get("baseline: medijan treninga"),
                       "MAE_sati_ridge": m.get("ML: ridge regresija"),
                       "MAE_sati_gb": m.get("ML: gradient boosting"),
                       "MAE_sati_rf": m.get("ML: random forest"),
                       "sati_model_odabran": odabran.iloc[0] if len(odabran) else ""})

    *r1, kod_2026 = main("2026-01", "_samo_2026", False)
    red("samo 2026.", *r1, kod_2026)
    *r2, kod2 = main(None, "_isti_cilj", False, kodovi=kod_2026)
    red("2021.-2026., isti cilj kao 2026.", *r2, kod2)
    *r3, kod3 = main(None, "", True)
    red("2021.-2026., sve česte grupe (u aplikaciji)", *r3, kod3)
    u = pd.DataFrame(redovi)
    u.to_csv(RES / "ml_usporedba_kolicine.csv", index=False)
    print("\nUSPOREDBA (isti test rujan-studeni 2026.):\n", u.to_string(index=False))


if __name__ == "__main__":
    usporedba()
