"""
modele_prediction.py
Premier modele de prediction a +15 et +30 minutes, compare a une reference simple.

Ce qu'on predit : la VARIATION de ln(resistance) entre maintenant et dans 15 (ou 30) minutes.
  - variation negative = la resistance baisse = la pollution detectee augmente
  - ln(R) : une variation de 0,10 correspond a environ 10 % de la resistance
Reference ("persistance") : dans 15 minutes, ce sera pareil -> variation = 0.

"""

import os

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor

# ====== REGLAGES ======
HORIZONS = [15, 30]        # minutes
PART_TEST = 0.20           # derniers 20 % du temps reserves au test
# ======================

DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_ENTREE = os.path.join(DOSSIER, "donnees_minute.csv")

d = pd.read_csv(F_ENTREE)
d["minute_utc"] = pd.to_datetime(d["minute_utc"], utc=True)
d = d.set_index("minute_utc").sort_index()

# Grille complete d'une ligne par minute (les minutes absentes deviennent vides)
g = d[["ln_resistance", "temperature", "humidite"]].resample("1min").first()

# ---------- Variables explicatives (uniquement du passe) ----------
X = pd.DataFrame(index=g.index)
X["ln_r"] = g["ln_resistance"]
for k in (5, 15, 30, 60):
    X["var_%d" % k] = g["ln_resistance"] - g["ln_resistance"].shift(k)
X["humidite"] = g["humidite"]
X["temperature"] = g["temperature"]
X["var_hum_30"] = g["humidite"] - g["humidite"].shift(30)
heure = g.index.hour + g.index.minute / 60.0
X["heure_sin"] = np.sin(2 * np.pi * heure / 24)
X["heure_cos"] = np.cos(2 * np.pi * heure / 24)

coupure = g.index[int(len(g) * (1 - PART_TEST))]
print("Coupure train/test : %s (UTC)" % coupure.strftime("%Y-%m-%d %H:%M"))

for h in HORIZONS:
    y = g["ln_resistance"].shift(-h) - g["ln_resistance"]
    tout = X.copy()
    tout["y"] = y
    tout = tout.dropna()

    # Entrainement : cibles qui ne regardent pas dans la periode de test
    train = tout[tout.index <= coupure - pd.Timedelta(minutes=h)]
    test = tout[tout.index > coupure]

    print("\n=== Prevision a +%d minutes ===" % h)
    print("  exemples d'entrainement : %d | exemples de test : %d" % (len(train), len(test)))
    if len(train) < 500 or len(test) < 200:
        print("  Pas assez de donnees continues pour ce test.")
        continue

    cols = [c for c in tout.columns if c != "y"]
    modele = RandomForestRegressor(n_estimators=200, min_samples_leaf=20,
                                   n_jobs=-1, random_state=0)
    modele.fit(train[cols], train["y"])
    pred = modele.predict(test[cols])
    vrai = test["y"].to_numpy()

    mae_ref = np.mean(np.abs(vrai))                   # reference : variation nulle
    mae_mod = np.mean(np.abs(vrai - pred))
    rmse_ref = np.sqrt(np.mean(vrai ** 2))
    rmse_mod = np.sqrt(np.mean((vrai - pred) ** 2))

    print("  MAE  reference (pareil)  : %.4f   (~ %.1f %% de la resistance)" % (mae_ref, 100 * (np.exp(mae_ref) - 1)))
    print("  MAE  Random Forest       : %.4f   (~ %.1f %%)" % (mae_mod, 100 * (np.exp(mae_mod) - 1)))
    print("  RMSE reference           : %.4f" % rmse_ref)
    print("  RMSE Random Forest       : %.4f" % rmse_mod)
    gain = 100 * (1 - mae_mod / mae_ref)
    print("  Gain du modele sur la reference (MAE) : %+.1f %%" % gain)

    imp = pd.Series(modele.feature_importances_, index=cols).sort_values(ascending=False)
    print("  Variables les plus utilisees :", ", ".join("%s (%.2f)" % (k, v) for k, v in imp.head(4).items()))

print("\nA retenir : un gain proche de 0 ou negatif signifie que le modele n'apporte rien de plus que 'ce sera pareil'.")