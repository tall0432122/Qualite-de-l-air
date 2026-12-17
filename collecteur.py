"""
collecteur.py
1) Copie les mesures de Firebase vers un fichier local (par pages, de façon incrémentale)
2) Les fusionne avec mesures_locales.csv (sans doublons, grâce à "ts")
3) Produit archive_mesures.csv et rapport_archive.txt

Aucune installation nécessaire (bibliothèques standard de Python).
Relancer ce script quand on veut mettre l'archive à jour.
"""

import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

# ====== RÉGLAGES ======
DB_URL = "https://qualite-de-l-air-64eae-default-rtdb.firebaseio.com"
CHEMIN = "QualiteAir/ESP8266_01/Mesures"
TAILLE_PAGE = 5000
TS_MIN_VALIDE = 1700000000      # avant cette date (nov. 2023) : heure invalide (ex. 1970)
SEUIL_TROU_S = 180              # un trou = plus de 3 minutes sans mesure
RZERO_REF = 24.1                # calibration en air exterieur du 2026-12-06
# ======================

DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_BRUT = os.path.join(DOSSIER, "firebase_brut.csv")
F_ETAT = os.path.join(DOSSIER, "etat_collecteur.json")
F_LOCAL = os.path.join(DOSSIER, "mesures_locales.csv")
F_ARCHIVE = os.path.join(DOSSIER, "archive_mesures.csv")
F_RAPPORT = os.path.join(DOSSIER, "rapport_archive.txt")

CHAMPS_MESURE = ["temperature", "humidite", "co2_ppm", "mq_brut",
                 "mq_resistance", "mq_ratio", "chauffe", "source"]
COLS_BRUT = ["cle", "ts"] + CHAMPS_MESURE + ["ancienne_version"]
COLS_ARCHIVE = ["ts", "date_utc"] + CHAMPS_MESURE + ["indice_recalcule", "origine", "ancienne_version", "ts_origine"]

# ---------- Petits outils ----------

def nombre(valeur):
    """Convertit en nombre, ou None si impossible."""
    try:
        x = float(valeur)
    except (TypeError, ValueError):
        return None
    if x != x or x in (float("inf"), float("-inf")):
        return None
    return x


def texte(x):
    """Nombre -> texte pour le CSV ('' si absent)."""
    return "" if x is None else ("%.6g" % x)


def ts_depuis_texte(t):
    """'2026-11-10T12:00:00' ou '...Z' (UTC) -> secondes depuis 1970, ou None."""
    if not isinstance(t, str):
        return None
    t = t.strip()
    if t.endswith("Z"):
        t = t[:-1]
    try:
        d = datetime.strptime(t, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return int(d.timestamp())


def date_utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def indice_recalcule(resistance_texte):
    """Indice recalcule avec RZERO_REF a partir de la resistance brute."""
    r = nombre(resistance_texte)
    if r is None or r <= 0:
        return ""
    return texte(116.6020682 * (r / RZERO_REF) ** -2.769034857)

def lire_etat():
    if os.path.exists(F_ETAT):
        try:
            with open(F_ETAT, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    return {}


def sauver_etat(etat):
    with open(F_ETAT, "w", encoding="utf-8") as f:
        json.dump(etat, f)


# ---------- Étape 1 : télécharger Firebase ----------

def telecharger_page(apres_cle):
    """Télécharge une page de mesures, classées par clé (donc par ordre chronologique)."""
    params = {"orderBy": '"$key"', "limitToFirst": str(TAILLE_PAGE)}
    if apres_cle:
        params["startAt"] = '"%s"' % apres_cle
    url = "%s/%s.json?%s" % (DB_URL, CHEMIN, urllib.parse.urlencode(params))

    for essai in range(1, 4):
        try:
            with urllib.request.urlopen(url, timeout=60) as reponse:
                donnees = json.loads(reponse.read().decode("utf-8"))
            return donnees or {}
        except urllib.error.HTTPError as erreur:
            if erreur.code in (401, 403):
                print("\nAcces refuse par Firebase (erreur %d)." % erreur.code)
                print("Les regles de la base empechent la lecture. Copie-moi l'onglet 'Regles'")
                print("de Realtime Database (il ne contient pas de secret).")
                sys.exit(1)
            print("Erreur HTTP %d (essai %d/3)." % (erreur.code, essai))
        except (urllib.error.URLError, OSError, ValueError) as erreur:
            print("Probleme de connexion (essai %d/3) : %s" % (essai, erreur))
        time.sleep(5)

    print("Impossible de joindre Firebase. Verifie ta connexion internet puis relance.")
    sys.exit(1)


def normaliser_firebase(cle, m):
    """Transforme une mesure Firebase en ligne du fichier brut."""
    if not isinstance(m, dict):
        return None

    ts = nombre(m.get("ts"))
    ancienne = 0
    if ts is None or ts < TS_MIN_VALIDE:
        ts = ts_depuis_texte(m.get("timestamp"))   # ancienne version : on lit l'ancien champ
        ancienne = 1
    if ts is not None and ts < TS_MIN_VALIDE:
        ts = None

    chauffe = m.get("chauffe")
    if chauffe is True:
        chauffe = "1"
    elif chauffe is False:
        chauffe = "0"
    else:
        chauffe = ""

    return {
        "cle": cle,
        "ts": "" if ts is None else int(ts),
        "temperature": texte(nombre(m.get("temperature"))),
        "humidite": texte(nombre(m.get("humidite"))),
        "co2_ppm": texte(nombre(m.get("co2_ppm"))),
        "mq_brut": texte(nombre(m.get("mq_brut"))),
        "mq_resistance": texte(nombre(m.get("mq_resistance"))),
        "mq_ratio": texte(nombre(m.get("mq_ratio"))),
        "chauffe": chauffe,
        "source": m.get("source") or "non_indique",
        "ancienne_version": ancienne,
    }


def collecter_firebase():
    print("1) Telechargement de Firebase...")
    etat = lire_etat()
    derniere = etat.get("derniere_cle")

    if derniere and not os.path.exists(F_BRUT):
        print("Fichier firebase_brut.csv introuvable : on recommence depuis le debut.")
        derniere = None

    nouveau_fichier = (not os.path.exists(F_BRUT)) or os.path.getsize(F_BRUT) == 0
    total = 0

    with open(F_BRUT, "a", newline="", encoding="utf-8") as f:
        ecrivain = csv.DictWriter(f, fieldnames=COLS_BRUT)
        if nouveau_fichier:
            ecrivain.writeheader()

        while True:
            page = telecharger_page(derniere)
            cles = sorted(page.keys())
            if derniere:
                cles = [c for c in cles if c > derniere]
            if not cles:
                break

            for cle in cles:
                ligne = normaliser_firebase(cle, page[cle])
                if ligne is not None:
                    ecrivain.writerow(ligne)
            f.flush()

            derniere = cles[-1]
            etat["derniere_cle"] = derniere
            sauver_etat(etat)
            total += len(cles)
            print("   %d nouvelles mesures recuperees..." % total)

            if len(page) < TAILLE_PAGE:
                break

    print("   Termine : %d nouvelles mesures depuis Firebase.\n" % total)


# ---------- Étape 2 : fusionner ----------

def lire_brut():
    lignes, sans_ts = [], 0
    if not os.path.exists(F_BRUT):
        return lignes, sans_ts
    with open(F_BRUT, newline="", encoding="utf-8") as f:
        for ligne in csv.DictReader(f):
            if ligne["ts"] == "":
                sans_ts += 1
            else:
                lignes.append(ligne)
    return lignes, sans_ts


def lire_local():
    lignes, ignorees = [], 0
    if not os.path.exists(F_LOCAL):
        print("   (mesures_locales.csv introuvable : on utilise Firebase seul)")
        return lignes, ignorees
    with open(F_LOCAL, newline="", encoding="utf-8") as f:
        for ligne in csv.DictReader(f):
            try:
                ts_carte = int(float(ligne.get("ts") or 0))
                if ts_carte >= TS_MIN_VALIDE:
                    ts, origine_ts = ts_carte, "carte"
                else:
                    ts, origine_ts = ts_depuis_texte(ligne.get("recu_utc")), "ordinateur"
                if ts is None or ts < TS_MIN_VALIDE:
                    ignorees += 1
                    continue
                lignes.append({
                    "ts": ts,
                    "ts_origine": origine_ts,
                    "temperature": texte(nombre(ligne.get("temperature"))),
                    "humidite": texte(nombre(ligne.get("humidite"))),
                    "co2_ppm": texte(nombre(ligne.get("co2_ppm"))),
                    "mq_brut": texte(nombre(ligne.get("mq_brut"))),
                    "mq_resistance": texte(nombre(ligne.get("mq_resistance"))),
                    "mq_ratio": texte(nombre(ligne.get("mq_ratio"))),
                    "chauffe": (ligne.get("chauffe") or "").strip(),
                    "source": "reel",
                })
            except (ValueError, TypeError):
                ignorees += 1   # ligne abimee (coupure pendant l'ecriture, par ex.)
    return lignes, ignorees


def fusionner():
    print("2) Fusion Firebase + CSV local...")
    archive = {}
    doublons_firebase = 0

    brut, sans_ts = lire_brut()
    for l in brut:
        ts = int(l["ts"])
        if ts in archive:
            doublons_firebase += 1
            continue
        ligne = {"ts": ts, "date_utc": date_utc(ts), "origine": "firebase",
                 "ancienne_version": l["ancienne_version"], "ts_origine": "carte"}
        for champ in CHAMPS_MESURE:
            ligne[champ] = l[champ]
        archive[ts] = ligne

    local, ignorees = lire_local()
    communes = 0
    for l in local:
        ts = l["ts"]
        if ts in archive:
            communes += 1
            archive[ts]["origine"] = "firebase+csv"
            for champ in CHAMPS_MESURE:
                if archive[ts][champ] == "" and l[champ] != "":
                    archive[ts][champ] = l[champ]
        else:
            ligne = {"ts": ts, "date_utc": date_utc(ts), "origine": "csv",
                     "ancienne_version": 0, "ts_origine": l["ts_origine"]}
            for champ in CHAMPS_MESURE:
                ligne[champ] = l[champ]
            archive[ts] = ligne

    lignes = [archive[k] for k in sorted(archive)]
    for l in lignes:
        l["indice_recalcule"] = indice_recalcule(l["mq_resistance"])

    temporaire = F_ARCHIVE + ".tmp"
    with open(temporaire, "w", newline="", encoding="utf-8") as f:
        ecrivain = csv.DictWriter(f, fieldnames=COLS_ARCHIVE)
        ecrivain.writeheader()
        ecrivain.writerows(lignes)
    try:
        os.replace(temporaire, F_ARCHIVE)
    except PermissionError:
        print("Impossible d'ecrire archive_mesures.csv : ferme-le s'il est ouvert dans Excel.")
        sys.exit(1)

    print("   %d mesures dans l'archive.\n" % len(lignes))
    return lignes, sans_ts, doublons_firebase, communes, ignorees


# ---------- Étape 3 : rapport ----------

def faire_rapport(lignes, sans_ts, doublons_firebase, communes, ignorees):
    r = []
    r.append("RAPPORT D'ARCHIVE  (genere le %s)" % date_utc(int(time.time())))
    r.append("=" * 60)
    r.append("Mesures dans l'archive : %d" % len(lignes))

    if not lignes:
        r.append("Aucune mesure exploitable.")
        return "\n".join(r)

    r.append("Premiere mesure : %s" % lignes[0]["date_utc"])
    r.append("Derniere mesure : %s" % lignes[-1]["date_utc"])

    par_origine = {}
    for l in lignes:
        par_origine[l["origine"]] = par_origine.get(l["origine"], 0) + 1
    r.append("")
    r.append("Par origine :")
    for origine in sorted(par_origine):
        r.append("  %-14s %d" % (origine, par_origine[origine]))

    anciennes = [l for l in lignes if str(l["ancienne_version"]) == "1"]
    nouvelles = [l for l in lignes if str(l["ancienne_version"]) != "1"]
    r.append("")
    r.append("Anciennes mesures (toutes les 5 s, sans chauffe ni valeurs brutes) : %d" % len(anciennes))
    r.append("Mesures de la version actuelle (1 par minute) : %d" % len(nouvelles))
    en_chauffe = sum(1 for l in nouvelles if l["chauffe"] == "1")
    r.append("  dont pendant la chauffe (a ecarter de l'entrainement) : %d" % en_chauffe)

    r.append("")
    r.append("Elements ecartes ou corriges :")
    r.append("  Mesures Firebase sans date valide (ecartees) : %d" % sans_ts)
    r.append("  Doublons dans Firebase (ecartes) : %d" % doublons_firebase)
    r.append("  Mesures presentes dans Firebase ET dans le CSV : %d" % communes)
    r.append("  Lignes du CSV local ignorees (abimees ou sans date) : %d" % ignorees)

    if len(nouvelles) >= 2:
        ts = [int(l["ts"]) for l in nouvelles]
        debut, fin = ts[0], ts[-1]
        minutes_attendues = fin // 60 - debut // 60 + 1
        minutes_couvertes = len(set(t // 60 for t in ts))
        r.append("")
        r.append("DISPONIBILITE (par minute : au moins une mesure dans la minute)")
        r.append("  Minutes couvertes : %d sur %d  =  %.1f %%"
                 % (minutes_couvertes, minutes_attendues,
                    100.0 * minutes_couvertes / minutes_attendues))

        trous = []
        for avant, apres in zip(ts, ts[1:]):
            if apres - avant > SEUIL_TROU_S:
                trous.append((apres - avant, avant, apres))
        r.append("  Trous de plus de %d min : %d" % (SEUIL_TROU_S // 60, len(trous)))
        if trous:
            r.append("  Les plus longs :")
            for duree, avant, apres in sorted(trous, reverse=True)[:8]:
                r.append("    %6.1f h   du %s  au  %s" % (duree / 3600.0, date_utc(avant), date_utc(apres)))

    return "\n".join(r)


def main():
    collecter_firebase()
    lignes, sans_ts, doublons, communes, ignorees = fusionner()
    texte_rapport = faire_rapport(lignes, sans_ts, doublons, communes, ignorees)
    with open(F_RAPPORT, "w", encoding="utf-8") as f:
        f.write(texte_rapport + "\n")
    print(texte_rapport)
    print("\nFichiers produits : archive_mesures.csv et rapport_archive.txt")


if __name__ == "__main__":
    main()