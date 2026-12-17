"""
preparer_donnees.py
Construit donnees_minute.csv : une ligne par minute, donnees nettoyees.
Ecarte les mesures invalides, puis estime l'effet de l'humidite et de la temperature.

Lancer :  python preparer_donnees.py      (apres python collecteur.py)
"""

import os

import numpy as np
import pandas as pd

# ====== REGLAGES ======
STAB_MIN = 30                  # minutes ecartees apres la fin du drapeau "chauffe"
TEMP_MIN, TEMP_MAX = 0, 50     # plage du DHT11 (en C)
HUM_MIN, HUM_MAX = 5, 95       # en dehors : erreur de lecture
RES_MIN, RES_MAX = 1, 100      # kOhm : 2036 = capteur de gaz debranche ou non alimente
# ======================

DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_ARCHIVE = os.path.join(DOSSIER, "archive_mesures.csv")
F_SORTIE = os.path.join(DOSSIER, "donnees_minute.csv")

df = pd.read_csv(F_ARCHIVE)
for col in ["ts", "temperature", "humidite", "mq_resistance", "chauffe"]:
    df[col] = pd.to_numeric(df[col], errors="coerce")
df = df.dropna(subset=["ts"]).sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
df["date"] = pd.to_datetime(df["ts"], unit="s", utc=True)

total = len(df)
chauffe = df["chauffe"] == 1
dernier = df["ts"].where(chauffe).ffill()
stab = (~chauffe) & ((df["ts"] - dernier) / 60.0 < STAB_MIN)
res_inval = ~df["mq_resistance"].between(RES_MIN, RES_MAX)
dht_inval = (~df["temperature"].between(TEMP_MIN, TEMP_MAX)) | (~df["humidite"].between(HUM_MIN, HUM_MAX))

print("NETTOYAGE (sur %d mesures)" % total)
print("  chauffe (drapeau de la carte)          : %d" % chauffe.sum())
print("  stabilisation (+%d min)                 : %d" % (STAB_MIN, (stab & ~chauffe).sum()))
print("  resistance invalide (hors %d-%d kOhm)   : %d" % (RES_MIN, RES_MAX, (res_inval & ~chauffe & ~stab).sum()))
print("  DHT11 invalide (temperature/humidite)  : %d" % (dht_inval & ~chauffe & ~stab).sum())

garde = df[~chauffe & ~stab & ~res_inval].copy()
garde.loc[dht_inval.reindex(garde.index), ["temperature", "humidite"]] = np.nan   # on garde la resistance seule

garde = garde.set_index("date")
minute = garde[["mq_resistance", "temperature", "humidite"]].resample("1min").median()
minute["n_mesures"] = garde["mq_resistance"].resample("1min").count()
minute = minute.dropna(subset=["mq_resistance"])
minute["ln_resistance"] = np.log(minute["mq_resistance"])

# Effet de l'humidite et de la temperature : regression de ln(R) sur T et H
complet = minute.dropna(subset=["temperature", "humidite"])
X = np.column_stack([np.ones(len(complet)), complet["humidite"], complet["temperature"]])
y = complet["ln_resistance"].to_numpy()
coef, *_ = np.linalg.lstsq(X, y, rcond=None)
pred = X @ coef
r2 = 1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()

print("\nEFFET ESTIME (regression de ln(resistance) sur humidite et temperature)")
print("  minutes utilisees : %d" % len(complet))
print("  +10 points d'humidite   -> resistance x %.2f  (%+.0f %%)" % (np.exp(10 * coef[1]), 100 * (np.exp(10 * coef[1]) - 1)))
print("  +1 degre de temperature -> resistance x %.3f (%+.1f %%)" % (np.exp(coef[2]), 100 * (np.exp(coef[2]) - 1)))
print("  part de variance expliquee (R2) : %.2f" % r2)
print("  (indicatif : les evenements et la derive du capteur ne sont pas modelises)")

minute["ln_residu"] = np.nan
minute.loc[complet.index, "ln_residu"] = y - pred

minute.index.name = "minute_utc"
minute.to_csv(F_SORTIE, float_format="%.4f")
print("\n%d minutes ecrites dans %s" % (len(minute), F_SORTIE))


# ---------- Pannes par jour : part de mesures invalides (hors chauffe) ----------
hors = df[~chauffe].copy()
hors["jour"] = hors["date"].dt.strftime("%Y-%m-%d")
hors["capteur_gaz_invalide"] = res_inval[~chauffe]
hors["dht11_invalide"] = dht_inval[~chauffe]
print("\nPANNES PAR JOUR (% de mesures invalides)")
print((hors.groupby("jour")[["capteur_gaz_invalide", "dht11_invalide"]].mean() * 100).round(1).to_string())