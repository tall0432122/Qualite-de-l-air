"""
simulateur_benchmark.py
Partie Big Data : genere des mesures SIMULEES de nombreux capteurs, les ecrit au format Parquet,
puis chronometre le traitement avec plusieurs outils (pandas, DuckDB).

Toutes les donnees produites sont SIMULEES : la colonne "source" vaut "simule" et les fichiers
s'appellent simule_*.parquet. Elles ne servent qu'a tester la charge, jamais a evaluer un modele.

Installation (une seule fois) :  python -m pip install pyarrow duckdb pandas numpy
Lancer :  python simulateur_benchmark.py
Resultats : resultats_benchmark.csv (+ affichage a l'ecran)
"""

import os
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
# ======================

DOSSIER = os.path.dirname(os.path.abspath(__file__))
D_DONNEES = os.path.join(DOSSIER, "donnees_simulees")
F_RESULTATS = os.path.join(DOSSIER, "resultats_benchmark.csv")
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
    """Ecrit le fichier Parquet d'un scenario et renvoie (chemin, nb_lignes, secondes, Mo)."""
    n_capteurs = -(-total // MINUTES)    # arrondi vers le haut
    chemin = os.path.join(D_DONNEES, "simule_%d.parquet" % total)
    debut = time.perf_counter()
    writer = None
    premier = 0
    while premier < n_capteurs:
        n = min(CAPTEURS_PAR_LOT, n_capteurs - premier)
        table = lot(premier, n)
        if writer is None:
            writer = pq.ParquetWriter(chemin, table.schema, compression="snappy")
        writer.write_table(table)
        premier += n
    writer.close()
    duree = time.perf_counter() - debut
    lignes = pq.ParquetFile(chemin).metadata.num_rows
    return chemin, lignes, duree, os.path.getsize(chemin) / 1e6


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
    debut = time.perf_counter()
    try:
        groupes = fonction(chemin)
    except MemoryError:
        return None, None
    return time.perf_counter() - debut, groupes


lignes_resultats = []
print("Toutes les donnees de ce test sont SIMULEES (source = 'simule').\n")
for total in SCENARIOS:
    print("--- Scenario : %s mesures simulees ---" % format(total, ","))
    chemin, nb, t_ecriture, mo = generer(total)
    print("Ecriture Parquet : %.1f s  (%.0f mesures/s, fichier de %.1f Mo)" % (t_ecriture, nb / t_ecriture, mo))
    lignes_resultats.append({"mesures": nb, "etape": "ecriture parquet", "outil": "pyarrow",
                             "secondes": round(t_ecriture, 2), "mesures_par_s": round(nb / t_ecriture)})

    outils = [("pandas", avec_pandas)]
    if duckdb is not None:
        outils.append(("duckdb", avec_duckdb))
    for nom, fonction in outils:
        duree, groupes = chronometrer(fonction, chemin)
        if duree is None:
            print("%-8s memoire insuffisante" % nom)
            continue
        print("%-8s agregation par capteur et par heure : %6.2f s  (%.0f mesures/s, %d groupes)"
              % (nom, duree, nb / duree, groupes))
        lignes_resultats.append({"mesures": nb, "etape": "agregation capteur x heure", "outil": nom,
                                 "secondes": round(duree, 2), "mesures_par_s": round(nb / duree)})
    print()

pd.DataFrame(lignes_resultats).to_csv(F_RESULTATS, index=False)
print("Resultats enregistres dans :", F_RESULTATS)