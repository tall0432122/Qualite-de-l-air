"""
calibration.py
Calcule la valeur RZERO (R0) du MQ-135 à partir d'une période passée en air propre.

Utilisation :
    python calibration.py "2026-12-05 16:00" "2026-12-05 16:15"
(heures en UTC, identiques à ton heure locale en Mauritanie)
"""

import csv
import os
import statistics
import sys
from datetime import datetime

FICHIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mesures_locales.csv")

# Valeur de la formule : R0 = facteur * Rs  (pour 400 ppm, 415 ppm, 420 ppm)
FACTEURS = {400: 1.5605, 415: 1.5816, 420: 1.5886}


def lire_heure(texte):
    return datetime.strptime(texte, "%Y-%m-%d %H:%M")


def main():
    if len(sys.argv) != 3:
        print('Utilisation : python calibration.py "2026-12-05 16:00" "2026-12-05 16:15"')
        sys.exit(1)

    debut, fin = lire_heure(sys.argv[1]), lire_heure(sys.argv[2])
    resistances, temperatures, humidites = [], [], []

    with open(FICHIER, newline="", encoding="utf-8") as f:
        for ligne in csv.DictReader(f):
            try:
                heure = datetime.strptime(ligne["recu_utc"], "%Y-%m-%dT%H:%M:%SZ")
                if not (debut <= heure <= fin):
                    continue
                if ligne["chauffe"].strip() == "1":
                    continue
                resistances.append(float(ligne["mq_resistance"]))
                temperatures.append(float(ligne["temperature"]))
                humidites.append(float(ligne["humidite"]))
            except (ValueError, KeyError):
                continue

    if len(resistances) < 10:
        print("Pas assez de mesures dans cette periode : %d (minimum 10)." % len(resistances))
        sys.exit(1)

    rs = statistics.median(resistances)
    variation = 100.0 * statistics.pstdev(resistances) / rs

    print("Mesures utilisees : %d" % len(resistances))
    print("Resistance mediane en air propre (Rs) : %.2f" % rs)
    print("Variation pendant la periode : %.1f %%" % variation)
    print("Temperature mediane : %.1f C   Humidite mediane : %.1f %%"
          % (statistics.median(temperatures), statistics.median(humidites)))
    print()
    for ppm, facteur in FACTEURS.items():
        print("R0 si l'air = %d ppm : %.2f" % (ppm, rs * facteur))
    print()
    print("Valeur conseillee : RZERO = %.1f   (hypothese : 415 ppm)" % (rs * FACTEURS[415]))
    print("Ancienne valeur   : 25.5")

    if variation > 5:
        print("\nATTENTION : le signal a varie de plus de 5 %% : le capteur n'etait pas stable,")
        print("ou l'air n'etait pas constant. Refais la mesure plus longtemps.")


if __name__ == "__main__":
    main()