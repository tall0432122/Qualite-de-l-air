"""
enregistreur.py
Enregistre sur l'ordinateur les mesures envoyées par l'ESP8266 par le câble USB.
Fonctionne même sans internet. Arrêt : Ctrl + C.
"""

import csv
import os
import time
from datetime import datetime, timezone

import serial  # installé avec : pip install pyserial

PORT = "COM6"      # le port indiqué dans Arduino IDE
VITESSE = 9600
# ========================

DOSSIER = os.path.dirname(os.path.abspath(__file__))
FICHIER = os.path.join(DOSSIER, "mesures_locales.csv")

ENTETE = ["recu_utc", "ts", "temperature", "humidite", "co2_ppm",
          "mq_brut", "mq_resistance", "mq_ratio", "chauffe", "wifi"]


def maintenant_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ouvrir_csv():
    nouveau = (not os.path.exists(FICHIER)) or os.path.getsize(FICHIER) == 0
    fichier = open(FICHIER, "a", newline="", encoding="utf-8")
    ecrivain = csv.writer(fichier)
    if nouveau:
        ecrivain.writerow(ENTETE)
        fichier.flush()
    return fichier, ecrivain


def ouvrir_port():
    ser = serial.Serial()
    ser.port = PORT
    ser.baudrate = VITESSE
    ser.timeout = 2
    # On essaie d'éviter que l'ouverture du port redémarre la carte
    ser.dtr = False
    ser.rts = False
    ser.open()
    return ser


def main():
    fichier, ecrivain = ouvrir_csv()
    print("Enregistrement dans :", FICHIER)
    print("Arret avec Ctrl + C.")
    ser = None

    try:
        while True:
            # (Re)connexion au port USB
            if ser is None:
                try:
                    ser = ouvrir_port()
                    print("Port", PORT, "ouvert.")
                except serial.SerialException as erreur:
                    print("Port indisponible :", erreur, "- nouvel essai dans 5 s.")
                    time.sleep(5)
                    continue

            # Lecture d'une ligne
            try:
                ligne = ser.readline().decode("utf-8", errors="replace").strip()
            except (serial.SerialException, OSError):
                print("Connexion USB perdue, nouvel essai dans 5 s.")
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None
                time.sleep(5)
                continue

            if not ligne.startswith("DATA;"):
                continue

            champs = ligne.split(";")[1:]
            if len(champs) != len(ENTETE) - 1:
                print("Ligne incomplete ignoree :", ligne)
                continue

            ecrivain.writerow([maintenant_utc()] + champs)
            fichier.flush()
            os.fsync(fichier.fileno())
            print(maintenant_utc(), "- mesure enregistree :", ";".join(champs))

    except KeyboardInterrupt:
        print("\nArret demande.")
    finally:
        fichier.close()
        if ser is not None:
            ser.close()


if __name__ == "__main__":
    main()