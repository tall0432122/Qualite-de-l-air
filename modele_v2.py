"""
modele_v2.py
Compare plusieurs modeles de prediction a +15 et +30 minutes, avec une validation
chronologique repetee (4 periodes de test successives) au lieu d'un seul decoupage.

On predit la VARIATION de ln(resistance) dans h minutes (negative = pollution detectee en hausse).

Modeles compares :
  1. Persistance        : "ce sera pareil" (variation = 0)  <- reference
  2. Retour a la base   : la resistance revient vers sa mediane des 6 dernieres heures
  3. Ridge (relatif)    : modele lineaire, variables relatives seulement
  4. RF (relatif)       : Random Forest, variables relatives seulement
  5. RF (+ humidite)    : idem + humidite et temperature
  6. RF (complet)       : idem + niveau absolu et heure (le modele de modele_prediction.py)

Installation : python -m pip install scikit-learn pandas numpy
Lancer :  python modele_v2.py        (apres python preparer_donnees.py)
"""

import os

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

# ====== REGLAGES ======
HORIZONS = [15, 30]                    # minutes
COUPURES = [0.50, 0.625, 0.75, 0.875]  # debuts des periodes de test (part des echantillons)
FENETRE_BASE_MIN = 360                 # base = mediane des 6 dernieres heures
# ======================

DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_ENTREE = os.path.join(DOSSIER, "donnees_minute.csv")

d = pd.read_csv(F_ENTREE)
d["minute_utc"] = pd.to_datetime(d["minute_utc"], utc=True)
d = d.set_index("minute_utc").sort_index()
g = d[["ln_resistance", "temperature", "humidite"]].resample("1min").first()

# ---------- Variables explicatives (uniquement du passe) ----------
X = pd.DataFrame(index=g.index)
X["ln_r"] = g["ln_resistance"]
for k in (5, 15, 30, 60):
    X["var_%d" % k] = g["ln_resistance"] - g["ln_resistance"].shift(k)
base = g["ln_resistance"].rolling(FENETRE_BASE_MIN, min_periods=FENETRE_BASE_MIN // 2).median()
X["ecart_base"] = g["ln_resistance"] - base
X["humidite"] = g["humidite"]
X["temperature"] = g["temperature"]
X["var_hum_30"] = g["humidite"] - g["humidite"].shift(30)
heure = g.index.hour + g.index.minute / 60.0
X["heure_sin"] = np.sin(2 * np.pi * heure / 24)
X["heure_cos"] = np.cos(2 * np.pi * heure / 24)

REL = ["var_5", "var_15", "var_30", "var_60", "ecart_base"]
HUM = REL + ["var_hum_30", "humidite", "temperature"]
FULL = HUM + ["ln_r", "heure_sin", "heure_cos"]


def rf():
    return RandomForestRegressor(n_estimators=150, min_samples_leaf=30, n_jobs=-1, random_state=0)


def evaluer(vrai, pred):
    e = vrai - pred
    return np.mean(np.abs(e)), np.sqrt(np.mean(e ** 2))


for h in HORIZONS:
    tout = X.copy()
    tout["y"] = g["ln_resistance"].shift(-h) - g["ln_resistance"]
    tout = tout.dropna()
    n = len(tout)
    bornes = [tout.index[int(n * q)] for q in COUPURES] + [tout.index[-1]]

    resultats = {}   # modele -> liste de (mae, rmse) par periode
    for i in range(len(COUPURES)):
        debut, fin = bornes[i], bornes[i + 1]
        train = tout[tout.index <= debut - pd.Timedelta(minutes=h)]
        test = tout[(tout.index > debut) & (tout.index <= fin)]
        if len(train) < 500 or len(test) < 100:
            continue
        vrai = test["y"].to_numpy()

        preds = {"1. Persistance": np.zeros(len(test))}

        # 2. Retour a la base : y = b * ecart_base (regression sans constante)
        e_tr, e_te = train["ecart_base"].to_numpy(), test["ecart_base"].to_numpy()
        b = (e_tr * train["y"].to_numpy()).sum() / (e_tr ** 2).sum()
        preds["2. Retour a la base"] = b * e_te

        ridge = make_pipeline(StandardScaler(), Ridge(alpha=10.0)).fit(train[REL], train["y"])
        preds["3. Ridge (relatif)"] = ridge.predict(test[REL])
        preds["4. RF (relatif)"] = rf().fit(train[REL], train["y"]).predict(test[REL])
        preds["5. RF (+ humidite)"] = rf().fit(train[HUM], train["y"]).predict(test[HUM])
        preds["6. RF (complet)"] = rf().fit(train[FULL], train["y"]).predict(test[FULL])

        for nom, p in preds.items():
            resultats.setdefault(nom, []).append(evaluer(vrai, p))

    print("\n=== Prevision a +%d minutes  (%d periodes de test) ===" % (h, len(resultats.get("1. Persistance", []))))
    if "1. Persistance" not in resultats:
        print("  Pas assez de donnees continues.")
        continue
    ref = np.array(resultats["1. Persistance"])
    print("  %-22s %8s %8s   %10s %10s   %s" % ("Modele", "MAE", "RMSE", "gain MAE", "gain RMSE", "periodes gagnees (RMSE)"))
    for nom, valeurs in resultats.items():
        v = np.array(valeurs)
        mae, rmse = v.mean(axis=0)
        g_mae = 100 * (1 - mae / ref[:, 0].mean())
        g_rmse = 100 * (1 - rmse / ref[:, 1].mean())
        gagnees = int((v[:, 1] < ref[:, 1]).sum())
        print("  %-22s %8.4f %8.4f   %+9.1f%% %+9.1f%%   %d / %d"
              % (nom, mae, rmse, g_mae, g_rmse, gagnees, len(v)))

print("\nLecture : un gain positif et des periodes gagnees sur (presque) toutes les periodes = le modele apporte quelque chose.")
print("Un gain proche de 0, ou gagne sur une seule periode, ne se distingue pas du hasard.")