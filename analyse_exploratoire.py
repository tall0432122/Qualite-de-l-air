"""
analyse_exploratoire.py
Premiere analyse de archive_mesures.csv :
- disponibilite et troncons continus
- courbes de chauffe apres chaque redemarrage
- profil sur 24 h, correlations avec la temperature et l'humidite
Produit le dossier figures/ et le fichier resume_analyse.txt

Installation (une seule fois) :  python -m pip install pandas matplotlib
Avant de lancer : python collecteur.py   (pour mettre l'archive a jour)
"""

import os

import matplotlib
matplotlib.use("Agg")           # pas de fenetre : on enregistre des images
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

# ====== REGLAGES ======
RZERO = 24.1                    # calibration en air exterieur du 2026-12-06
STAB_SUPP_MIN = 30              # minutes ecartees APRES la fin du drapeau "chauffe" (a ajuster avec la figure des chauffes)
MIN_TRONCON_UTILE = 90          # minutes : 60 min d'historique + 30 min de prevision
# ======================

DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_ARCHIVE = os.path.join(DOSSIER, "archive_mesures.csv")
D_FIG = os.path.join(DOSSIER, "figures")
F_RESUME = os.path.join(DOSSIER, "resume_analyse.txt")
os.makedirs(D_FIG, exist_ok=True)

lignes = []


def noter(texte=""):
    print(texte)
    lignes.append(texte)


# ---------- Chargement et nettoyage ----------
df = pd.read_csv(F_ARCHIVE)
for col in ["ts", "temperature", "humidite", "mq_brut", "mq_resistance", "mq_ratio", "chauffe"]:
    df[col] = pd.to_numeric(df[col], errors="coerce")

df = df.dropna(subset=["ts"]).sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
df["date"] = pd.to_datetime(df["ts"], unit="s", utc=True)

# Indice recalcule avec la calibration du 6 decembre
valide_r = df["mq_resistance"] > 0
df["indice"] = 116.6020682 * (df["mq_resistance"].where(valide_r) / RZERO) ** -2.769034857

# Chauffe (drapeau de la carte) + stabilisation supplementaire
df["dernier_chauffe"] = df["ts"].where(df["chauffe"] == 1).ffill()
df["min_apres_chauffe"] = (df["ts"] - df["dernier_chauffe"]) / 60.0
chauffe = df["chauffe"] == 1
stab = (~chauffe) & (df["min_apres_chauffe"] < STAB_SUPP_MIN)
propre = (~chauffe) & (~stab) & df["indice"].notna() & df["temperature"].notna() & df["humidite"].notna()

noter("ANALYSE EXPLORATOIRE  (heures en UTC = heure de Mauritanie)")
noter("=" * 60)
noter("Periode : %s  ->  %s" % (df["date"].iloc[0].strftime("%Y-%m-%d %H:%M"),
                                df["date"].iloc[-1].strftime("%Y-%m-%d %H:%M")))
noter("Mesures dans l'archive            : %d" % len(df))
noter("  dont chauffe (drapeau de la carte) : %d" % chauffe.sum())
noter("  dont stabilisation (+%d min)        : %d" % (STAB_SUPP_MIN, stab.sum()))
noter("  mesures retenues pour l'analyse    : %d" % propre.sum())

# ---------- Disponibilite et troncons ----------
toutes = df.set_index("date")["ts"].resample("1min").count() > 0
noter("")
noter("DISPONIBILITE")
noter("  Minutes avec au moins une mesure (toutes) : %.1f %%" % (100.0 * toutes.sum() / len(toutes)))

p = df[propre].set_index("date")
s = p[["indice", "temperature", "humidite", "mq_resistance"]].resample("1min").mean()
present = s["indice"].notna()
noter("  Minutes exploitables (hors chauffe)        : %.1f %%" % (100.0 * present.sum() / len(present)))

groupe = (present != present.shift()).cumsum()
resume_runs = present.groupby(groupe).agg(["first", "size"])
tron = resume_runs.loc[resume_runs["first"], "size"]

noter("")
noter("TRONCONS CONTINUS (minutes consecutives exploitables, hors chauffe)")
if len(tron):
    utiles = tron[tron >= MIN_TRONCON_UTILE]
    noter("  Nombre de troncons                : %d" % len(tron))
    noter("  Duree mediane                     : %.0f min" % tron.median())
    noter("  Duree maximale                    : %.1f h" % (tron.max() / 60.0))
    noter("  Troncons >= %d min (utilisables par le modele) : %d" % (MIN_TRONCON_UTILE, len(utiles)))
    noter("  Total dans ces troncons           : %.1f h" % (utiles.sum() / 60.0))
else:
    noter("  Aucun troncon exploitable.")

# ---------- Courbes de chauffe ----------
c = df["chauffe"] == 1
debut_boot = c & (~c.shift(1, fill_value=False) | (df["ts"].diff() > 300))
idx_boots = df.index[debut_boot]

rapports = {15: [], 30: [], 60: []}
fig, ax = plt.subplots(figsize=(10, 5))
n_courbes = 0
for i in idx_boots:
    t0 = df.at[i, "ts"]
    seg = df[(df["ts"] >= t0) & (df["ts"] <= t0 + 180 * 60) & (df["mq_resistance"] > 0)].reset_index(drop=True)
    cassures = np.where(seg["ts"].diff() > 300)[0]
    if len(cassures):
        seg = seg.iloc[:cassures[0]]
    if len(seg) < 3:
        continue
    x = ((seg["ts"] - t0) / 60.0).to_numpy()
    y = seg["mq_resistance"].to_numpy()
    if x[-1] < 30:
        continue
    ax.plot(x, y, lw=0.8, alpha=0.4)
    n_courbes += 1
    if x[-1] >= 120:
        ref = np.interp(120, x, y)
        for m in rapports:
            rapports[m].append(np.interp(m, x, y) / ref)

ax.axvline(15, color="k", ls="--", lw=0.8)
ax.set_xlabel("Minutes depuis le redemarrage de la carte")
ax.set_ylabel("Resistance du MQ-135 (kOhm)")
ax.set_title("Courbes de chauffe (%d redemarrages, trait pointille = fin du drapeau chauffe)" % n_courbes)
fig.tight_layout()
fig.savefig(os.path.join(D_FIG, "1_courbes_de_chauffe.png"), dpi=150)
plt.close(fig)

noter("")
noter("CHAUFFE APRES REDEMARRAGE")
noter("  Redemarrages detectes : %d (courbes d'au moins 30 min : %d)" % (len(idx_boots), n_courbes))
for m in (15, 30, 60):
    if rapports[m]:
        noter("  Resistance a %2d min / resistance a 120 min : mediane %.2f  (sur %d redemarrages)"
              % (m, np.median(rapports[m]), len(rapports[m])))
noter("  (un rapport de 1,00 signifie que le capteur est deja stable)")

# ---------- Figure 2 : evolution dans le temps ----------
s10 = s.resample("10min").mean()
fig, ax = plt.subplots(2, 1, figsize=(11, 6), sharex=True)
ax[0].plot(s10.index, s10["indice"], lw=1, color="#e67e22")
ax[0].axhline(800, ls="--", color="#f39c12", lw=0.8)
ax[0].axhline(1000, ls="--", color="#e74c3c", lw=0.8)
ax[0].set_ylabel("Indice (ppm eq. CO2 estime)")
ax[0].set_title("Evolution de l'indice, de la temperature et de l'humidite (moyennes sur 10 min, hors chauffe)")
ax[1].plot(s10.index, s10["temperature"], lw=1, color="#e74c3c")
ax[1].set_ylabel("Temperature (C)", color="#e74c3c")
ax2 = ax[1].twinx()
ax2.plot(s10.index, s10["humidite"], lw=1, color="#3498db")
ax2.set_ylabel("Humidite (%)", color="#3498db")
fig.autofmt_xdate()
fig.tight_layout()
fig.savefig(os.path.join(D_FIG, "2_evolution.png"), dpi=150)
plt.close(fig)

# ---------- Figure 3 : disponibilite par jour ----------
par_jour = present.groupby(present.index.date).sum() / 1440.0 * 100.0
fig, ax = plt.subplots(figsize=(10, 4))
ax.bar([str(j) for j in par_jour.index], par_jour.values, color="#3498db")
ax.set_ylabel("Minutes exploitables (% de la journee)")
ax.set_title("Disponibilite par jour (premier et dernier jours partiels)")
plt.setp(ax.get_xticklabels(), rotation=45, ha="right")
fig.tight_layout()
fig.savefig(os.path.join(D_FIG, "3_disponibilite_par_jour.png"), dpi=150)
plt.close(fig)

# ---------- Profil sur 24 h ----------
profil = s.groupby(s.index.hour)[["indice", "temperature", "humidite"]].mean()
fig, ax = plt.subplots(3, 1, figsize=(9, 7), sharex=True)
for a, col, couleur, nom in zip(ax, ["indice", "temperature", "humidite"],
                                ["#e67e22", "#e74c3c", "#3498db"],
                                ["Indice (ppm eq. CO2)", "Temperature (C)", "Humidite (%)"]):
    a.plot(profil.index, profil[col], marker="o", color=couleur)
    a.set_ylabel(nom)
ax[2].set_xlabel("Heure de la journee (UTC = Mauritanie)")
ax[0].set_title("Profil moyen sur 24 h")
fig.tight_layout()
fig.savefig(os.path.join(D_FIG, "4_profil_24h.png"), dpi=150)
plt.close(fig)

# ---------- Correlations ----------
cor = s[["indice", "mq_resistance", "temperature", "humidite"]].corr(method="spearman")
noter("")
noter("CORRELATIONS DE SPEARMAN (minutes exploitables)")
noter("  indice        / temperature : %+.2f" % cor.loc["indice", "temperature"])
noter("  indice        / humidite    : %+.2f" % cor.loc["indice", "humidite"])
noter("  mq_resistance / temperature : %+.2f" % cor.loc["mq_resistance", "temperature"])
noter("  mq_resistance / humidite    : %+.2f" % cor.loc["mq_resistance", "humidite"])
noter("  (une correlation n'est pas une cause : elle indique une dependance possible)")

echantillon = s.dropna()
if len(echantillon) > 5000:
    echantillon = echantillon.sample(5000, random_state=0)
fig, ax = plt.subplots(1, 2, figsize=(11, 4.5))
ax[0].scatter(echantillon["temperature"], echantillon["indice"], s=4, alpha=0.3, color="#e74c3c")
ax[0].set_xlabel("Temperature (C)")
ax[0].set_ylabel("Indice (ppm eq. CO2)")
ax[1].scatter(echantillon["humidite"], echantillon["indice"], s=4, alpha=0.3, color="#3498db")
ax[1].set_xlabel("Humidite (%)")
ax[1].set_ylabel("Indice (ppm eq. CO2)")
fig.suptitle("Indice du MQ-135 en fonction de la temperature et de l'humidite")
fig.tight_layout()
fig.savefig(os.path.join(D_FIG, "5_indice_vs_temp_humidite.png"), dpi=150)
plt.close(fig)

# ---------- Statistiques de l'indice ----------
noter("")
noter("INDICE (minutes exploitables, hors chauffe)")
for nom, valeur in s["indice"].describe().items():
    noter("  %-6s %.1f" % (nom, valeur))

with open(F_RESUME, "w", encoding="utf-8") as f:
    f.write("\n".join(lignes) + "\n")

print("\nFigures enregistrees dans :", D_FIG)
print("Resume enregistre dans    :", F_RESUME)
