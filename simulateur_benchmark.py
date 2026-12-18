"""
simulateur_benchmark.py  (version 2)
Partie Big Data : genere des mesures SIMULEES de nombreux capteurs, les ecrit au format Parquet,
puis chronometre le traitement avec plusieurs outils (pandas, DuckDB).

Changements de la version 2 :
  - la generation des donnees simulees et l'ecriture Parquet sont chronometrees SEPAREMENT
  - chaque mesure est repetee 3 fois : on garde la mediane (et le min/max)
  - l'environnement (ordinateur, versions des outils) est enregistre pour le memoire

Toutes les donnees produites sont SIMULEES : la colonne "source" vaut "simule" et les fichiers
s'appellent simule_*.parquet. Elles ne servent qu'a tester la charge, jamais a evaluer un modele.

Installation (une seule fois) :  python -m pip install pyarrow duckdb pandas numpy
Lancer :  python simulateur_benchmark.py
Resultats : resultats_benchmark.csv et environnement_benchmark.txt
"""

import os
import platform
import statistics
import sys
import time

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

try:
    import duckdb
except ImportError:
    duckdb = None

# ====== REGLAGES ======
SCENARIOS = [100_000, 1_000_000, 10_000_000]   # nombre total de mesures simulees
# (retire 10_000_000 si ton ordinateur a moins de 8 Go de memoire)
MINUTES = 1440                                  # une mesure par minute pendant 1 jour, par capteur
DEBUT_TS = 1796083200                           # 2026-12-01 00:00 UTC
CAPTEURS_PAR_LOT = 700                          # ~1 million de lignes par lot d'ecriture
REPETITIONS = 3                                 # nombre de mesures par outil (on garde la mediane)
# ======================

DOSSIER = os.path.dirname(os.path.abspath(__file__))
D_DONNEES = os.path.join(DOSSIER, "donnees_simulees")
F_RESULTATS = os.path.join(DOSSIER, "resultats_benchmark.csv")
F_ENV = os.path.join(DOSSIER, "environnement_benchmark.txt")
os.makedirs(D_DONNEES, exist_ok=True)
rng = np.random.default_rng(0)


def lot(premier_id, n_capteurs):
    """Mesures simulees de n_capteurs capteurs pendant MINUTES minutes."""
    t = np.arange(MINUTES)
    base = rng.normal(3.0, 0.15, (n_capteurs, 1))                    # niveau propre a chaque capteur
    phase = rng.uniform(0, 2 * np.pi, (n_capteurs, 1))
    cycle = 0.10 * np.sin(2 * np.pi * t / 1440 + phase)              # cycle journalier
    bruit = rng.normal(0, 0.03, (n_capteurs, MINUTES))
    debuts = rng.random((n_capteurs, MINUTES)) < 0.002               # evenements : baisse de 10 min
    cs = np.cumsum(debuts, axis=1)
    decale = np.pad(cs, ((0, 0), (10, 0)))[:, :-10]
    evenement = (cs - decale) > 0
    ln_r = base + cycle + bruit - 0.4 * evenement
    hum = 25 + 15 * np.sin(2 * np.pi * t / 1440 + phase + 1.0) + rng.normal(0, 1, (n_capteurs, MINUTES))
    temp = 28 + 3 * np.sin(2 * np.pi * t / 1440 + phase) + rng.normal(0, 0.3, (n_capteurs, MINUTES))

    n = n_capteurs * MINUTES
    return pa.table({
        "capteur_id": pa.array(np.repeat(np.arange(premier_id, premier_id + n_capteurs), MINUTES).astype(np.int32)),
        "ts": pa.array(np.tile(DEBUT_TS + 60 * t, n_capteurs).astype(np.int64)),
        "temperature": pa.array(temp.reshape(-1).astype(np.float32)),
        "humidite": pa.array(hum.reshape(-1).astype(np.float32)),
        "resistance": pa.array(np.exp(ln_r).reshape(-1).astype(np.float32)),
        "source": pa.array(["simule"] * n),
    })


def generer(total):
    """Genere puis ecrit un fichier Parquet. Renvoie (chemin, lignes, s_generation, s_ecriture, Mo)."""
    n_capteurs = -(-total // MINUTES)    # arrondi vers le haut
    chemin = os.path.join(D_DONNEES, "simule_%d.parquet" % total)
    t_gen = 0.0
    t_ecr = 0.0
    writer = None
    premier = 0
    while premier < n_capteurs:
        n = min(CAPTEURS_PAR_LOT, n_capteurs - premier)
        d0 = time.perf_counter()
        table = lot(premier, n)
        t_gen += time.perf_counter() - d0

        d0 = time.perf_counter()
        if writer is None:
            writer = pq.ParquetWriter(chemin, table.schema, compression="snappy")
        writer.write_table(table)
        t_ecr += time.perf_counter() - d0
        premier += n

    d0 = time.perf_counter()
    writer.close()
    t_ecr += time.perf_counter() - d0
    lignes = pq.ParquetFile(chemin).metadata.num_rows
    return chemin, lignes, t_gen, t_ecr, os.path.getsize(chemin) / 1e6


def avec_pandas(chemin):
    df = pd.read_parquet(chemin, columns=["capteur_id", "ts", "resistance"])
    df["heure"] = df["ts"] // 3600
    res = df.groupby(["capteur_id", "heure"])["resistance"].agg(["mean", "min", "max"])
    return len(res)


def avec_duckdb(chemin):
    con = duckdb.connect()
    n = con.execute(
        "SELECT count(*) FROM (SELECT capteur_id, ts // 3600 AS heure, "
        "avg(resistance), min(resistance), max(resistance) "
        "FROM read_parquet(?) GROUP BY 1, 2)", [chemin]).fetchone()[0]
    con.close()
    return n


def chronometrer(fonction, chemin):
    """Repete la mesure et renvoie (mediane, minimum, maximum, nombre de groupes)."""
    durees, groupes = [], None
    for _ in range(REPETITIONS):
        debut = time.perf_counter()
        try:
            groupes = fonction(chemin)
        except MemoryError:
            return None
        durees.append(time.perf_counter() - debut)
    return statistics.median(durees), min(durees), max(durees), groupes


# ---------- Environnement (a recopier dans le memoire) ----------
env = [
    "Python %s" % sys.version.split()[0],
    "Systeme : %s %s" % (platform.system(), platform.release()),
    "Processeur : %s (%s coeurs logiques)" % (platform.processor(), os.cpu_count()),
    "pandas %s | pyarrow %s | duckdb %s" % (pd.__version__, pa.__version__, duckdb.__version__ if duckdb else "non installe"),
    "A noter a la main : memoire vive (Go) et type de disque (SSD ou HDD)",
]
with open(F_ENV, "w", encoding="utf-8") as f:
    f.write("\n".join(env) + "\n")
print("ENVIRONNEMENT")
print("\n".join("  " + ligne for ligne in env))

lignes_resultats = []


def noter(mesures, etape, outil, secondes, mini, maxi):
    lignes_resultats.append({
        "mesures": mesures, "etape": etape, "outil": outil,
        "secondes_mediane": round(secondes, 3), "secondes_min": round(mini, 3), "secondes_max": round(maxi, 3),
        "mesures_par_s": round(mesures / secondes),
    })


print("\nToutes les donnees de ce test sont SIMULEES (source = 'simule').")
for total in SCENARIOS:
    print("\n--- Scenario : %s mesures simulees ---" % format(total, ","))
    chemin, nb, t_gen, t_ecr, mo = generer(total)
    print("Generation des donnees simulees : %.2f s  (ce n'est PAS de l'ingestion)" % t_gen)
    print("Ecriture Parquet seule         : %.2f s  (%.0f mesures/s, fichier de %.1f Mo)" % (t_ecr, nb / t_ecr, mo))
    noter(nb, "generation (simulateur)", "numpy", t_gen, t_gen, t_gen)
    noter(nb, "ecriture parquet", "pyarrow", t_ecr, t_ecr, t_ecr)

    outils = [("pandas", avec_pandas)]
    if duckdb is not None:
        outils.append(("duckdb", avec_duckdb))
    for nom, fonction in outils:
        r = chronometrer(fonction, chemin)
        if r is None:
            print("%-8s memoire insuffisante" % nom)
            continue
        med, mini, maxi, groupes = r
        print("%-8s agregation capteur x heure : mediane %.3f s (min %.3f, max %.3f) | %.0f mesures/s | %d groupes"
              % (nom, med, mini, maxi, nb / med, groupes))
        noter(nb, "agregation capteur x heure", nom, med, mini, maxi)

pd.DataFrame(lignes_resultats).to_csv(F_RESULTATS, index=False)
print("\nResultats enregistres dans :", F_RESULTATS)
print("Environnement enregistre dans :", F_ENV)