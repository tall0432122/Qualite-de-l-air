"""
diagnostic.py
Repond a 5 questions apres l'analyse exploratoire :
1) la resistance du MQ-135 derive-t-elle d'un jour a l'autre ?
2) la session de calibration du 6 decembre est-elle representative ?
3) comment la resistance depend-elle de l'humidite et de la temperature ?
4) quelles sont les minutes extremes de l'indice ?
5) combien de temps le capteur met-il a se stabiliser apres un redemarrage ?

Lancer :  python diagnostic.py
"""

import os

import numpy as np
import pandas as pd

RZERO = 24.1
DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_ARCHIVE = os.path.join(DOSSIER, "archive_mesures.csv")

df = pd.read_csv(F_ARCHIVE)
for col in ["ts", "temperature", "humidite", "mq_resistance", "chauffe"]:
    df[col] = pd.to_numeric(df[col], errors="coerce")
df = df.dropna(subset=["ts"]).sort_values("ts").drop_duplicates("ts")
df["date"] = pd.to_datetime(df["ts"], unit="s", utc=True)
df = df.set_index("date")

# Valeurs medianes par minute, hors chauffe
ok = df[(df["chauffe"] != 1) & (df["mq_resistance"] > 0)]
m = ok[["mq_resistance", "temperature", "humidite"]].resample("1min").median().dropna()
m["indice"] = 116.6020682 * (m["mq_resistance"] / RZERO) ** -2.769034857

# --- 1) Derive jour par jour ---
print("1) RESISTANCE MEDIANE PAR JOUR (hors chauffe)")
jour = m.resample("1D").median()
jour["minutes"] = m["mq_resistance"].resample("1D").count()
jour = jour.dropna(subset=["mq_resistance"])
jour.index = jour.index.strftime("%Y-%m-%d")
print(jour[["mq_resistance", "temperature", "humidite", "minutes"]].round(1).to_string())

# --- 2) Session de calibration ---
print("\n2) SESSION DE CALIBRATION (6 dec. 13h45-14h00) COMPAREE AU RESTE DE LA JOURNEE")
debut_cal = pd.Timestamp("2026-12-06 13:45", tz="UTC")
fin_cal = pd.Timestamp("2026-12-06 14:00", tz="UTC")
cal = m[(m.index >= debut_cal) & (m.index <= fin_cal)]
jour6 = m[m.index.strftime("%Y-%m-%d") == "2026-12-06"]
reste = jour6.drop(cal.index, errors="ignore")
for nom, bloc in [("Session de calibration (dehors)", cal), ("Reste du 6 decembre (dedans)", reste)]:
    if len(bloc) == 0:
        print("  %-34s aucune mesure" % nom)
    else:
        print("  %-34s resistance %.1f | temperature %.1f C | humidite %.0f %% | %d minutes"
              % (nom, bloc["mq_resistance"].median(), bloc["temperature"].median(),
                 bloc["humidite"].median(), len(bloc)))

# --- 3) Effet de l'humidite et de la temperature ---
print("\n3) RESISTANCE MEDIANE SELON L'HUMIDITE")
m["classe_hum"] = pd.cut(m["humidite"], [0, 20, 30, 40, 50, 100])
print(m.groupby("classe_hum", observed=True)["mq_resistance"].agg(["count", "median"]).round(1).to_string())
print("\n   ... ET SELON LA TEMPERATURE")
m["classe_temp"] = pd.cut(m["temperature"], [0, 25, 28, 31, 34, 60])
print(m.groupby("classe_temp", observed=True)["mq_resistance"].agg(["count", "median"]).round(1).to_string())

# --- 4) Minutes extremes ---
print("\n4) MINUTES EXTREMES DE L'INDICE (R0 = %.1f)" % RZERO)
print("  Minutes avec indice > 1000 : %d sur %d" % ((m["indice"] > 1000).sum(), len(m)))
print("  Minutes avec indice < 100  : %d sur %d" % ((m["indice"] < 100).sum(), len(m)))
print("  Les 15 plus hautes :")
print(m.nlargest(15, "indice")[["mq_resistance", "temperature", "humidite", "indice"]].round(1).to_string())
print("  Les 5 plus basses :")
print(m.nsmallest(5, "indice")[["mq_resistance", "temperature", "humidite", "indice"]].round(1).to_string())

# --- 5) Stabilisation apres un redemarrage ---
print("\n5) RESISTANCE A 15 MIN / RESISTANCE A 120 MIN APRES UN REDEMARRAGE")
c = df["chauffe"] == 1
debut = c & (~c.shift(1, fill_value=False) | (df["ts"].diff() > 300))
ts_all = df["ts"].to_numpy()
COURT = "redemarrage court (arret < 30 min)"
LONG = "apres un arret long (> 30 min)"
groupes = {COURT: [], LONG: []}

for t0 in df.loc[debut, "ts"]:
    seg = df[(df["ts"] >= t0) & (df["ts"] <= t0 + 7200) & (df["mq_resistance"] > 0)]
    if len(seg) < 3 or (seg["ts"].diff() > 300).any():
        continue
    x = seg["ts"].to_numpy() - t0
    y = seg["mq_resistance"].to_numpy()
    if x[-1] < 7100:
        continue
    avant = ts_all[ts_all < t0]
    arret = (t0 - avant[-1]) if len(avant) else 0
    cle = LONG if arret > 1800 else COURT
    groupes[cle].append(np.interp(900, x, y) / np.interp(7200, x, y))

for nom, valeurs in groupes.items():
    if len(valeurs) == 0:
        print("  %-36s aucun cas" % nom)
        continue
    q = np.percentile(valeurs, [10, 50, 90])
    print("  %-36s %2d cas | 10%% : %.2f | mediane : %.2f | 90%% : %.2f"
          % (nom, len(valeurs), q[0], q[1], q[2]))
print("  (1,00 = deja stable ; plus on s'eloigne de 1, plus le capteur derive encore)")