import { initializeApp } from "https://www.gstatic.com/firebasejs/11.6.0/firebase-app.js";
import {
    getDatabase,
    ref,
    query,
    limitToLast,
    onChildAdded
} from "https://www.gstatic.com/firebasejs/11.6.0/firebase-database.js";

// Configuration Firebase
const firebaseConfig = {
  apiKey: "AIzaSyAffnFW9v10qGgp-a8Ie2MOK8aWdCKwccs",
  authDomain: "qualite-de-l-air-64eae.firebaseapp.com",
  databaseURL: "https://qualite-de-l-air-64eae-default-rtdb.firebaseio.com",
  projectId: "qualite-de-l-air-64eae",
  storageBucket: "qualite-de-l-air-64eae.appspot.com",
  messagingSenderId: "600561979802",
  appId: "1:600561979802:web:034e58fc0fb723d59e2a23",
  measurementId: "G-EW5328H7T8"
};

// ---------- Réglages ----------
const RZERO = 24.1;                       // calibration en air extérieur du 2026-12-06
const PLAGES = { "1h": 360, "6h": 2160, "24h": 8640 };   // nombre de mesures (1 toutes les 10 s)
const DELAI_HORS_LIGNE_MS = 3 * 60 * 1000;
const SEUIL_TROU_S = 180;                 // plus de 3 min sans mesure : la courbe est interrompue
const SEUIL_EXCELLENTE = 600;
const SEUIL_BONNE = 800;
const SEUIL_MOYENNE = 1000;

// ---------- Initialisation ----------
const app = initializeApp(firebaseConfig);
const database = getDatabase(app);
const mesuresRef = ref(database, "QualiteAir/ESP8266_01/Mesures");

const el = (id) => document.getElementById(id);

let points = [];          // mesures de la période affichée
let derniere = null;      // dernière mesure reçue
let arreter = null;       // fonction pour arrêter l'écoute en cours
let plageActuelle = "1h";
let minuteur = null;

// ---------- Fonctions utilitaires ----------
function nombre(valeur) {
    return Number.isFinite(valeur) ? valeur : null;
}

function afficherNombre(valeur, decimales) {
    return Number.isFinite(valeur) ? valeur.toFixed(decimales) : "--";
}

// Indice recalculé à partir de la résistance brute (sinon valeur envoyée par la carte)
function calculerIndice(m) {
    const r = nombre(m.mq_resistance);
    if (r !== null && r > 0) {
        return 116.6020682 * Math.pow(r / RZERO, -2.769034857);
    }
    return nombre(m.co2_ppm);
}

function lireDate(m) {
    if (Number.isFinite(m.ts) && m.ts > 1700000000) {
        return new Date(m.ts * 1000);
    }
    if (typeof m.timestamp === "string") {
        const texte = m.timestamp.endsWith("Z") ? m.timestamp : m.timestamp + "Z";
        const date = new Date(texte);
        if (!Number.isNaN(date.getTime()) && date.getTime() > 1.7e12) return date;
    }
    return null;
}

function formaterDate(date) {
    return date ? date.toLocaleString("fr-FR") : "--";
}

function heureCourte(secondes) {
    return new Date(secondes * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
}

function formaterDuree(ms) {
    const minutes = Math.floor(ms / 60000);
    if (minutes < 60) return minutes + " min";
    const heures = Math.floor(minutes / 60);
    if (heures < 48) return heures + " h";
    return Math.floor(heures / 24) + " j";
}

function niveauQualite(p) {
    if (p.chauffe) return { libelle: "En chauffe (non fiable)", classe: "chauffe" };
    if (p.indice === null) return { libelle: "--", classe: "inconnue" };
    if (p.indice < SEUIL_EXCELLENTE) return { libelle: "Excellente", classe: "excellente" };
    if (p.indice < SEUIL_BONNE) return { libelle: "Bonne", classe: "bonne" };
    if (p.indice < SEUIL_MOYENNE) return { libelle: "Moyenne", classe: "moyenne" };
    return { libelle: "Mauvaise", classe: "mauvaise" };
}

function genererAlerte(p) {
    if (p.chauffe) {
        return { message: "⏳ Capteur de gaz en chauffe : les valeurs du MQ-135 ne sont pas encore fiables.", classe: "neutre" };
    }
    if (p.indice === null && p.temp === null && p.hum === null) {
        return { message: "Données incomplètes.", classe: "neutre" };
    }
    if (p.indice !== null && p.indice > SEUIL_MOYENNE) {
        return { message: "⚠️ Indice de pollution élevé (estimation) ! Aérez immédiatement la pièce.", classe: "danger" };
    }
    if (p.indice !== null && p.indice > SEUIL_BONNE) {
        return { message: "🔶 Qualité moyenne (estimation) : pensez à ventiler.", classe: "alerte" };
    }
    if (p.temp !== null && p.temp > 35) {
        return { message: "🌡 Température élevée. Hydratez-vous bien.", classe: "alerte" };
    }
    if (p.hum !== null && p.hum < 30) {
        return { message: "💧 Air sec : pensez à humidifier la pièce.", classe: "alerte" };
    }
    if (p.indice === null) {
        return { message: "Indice du MQ-135 indisponible.", classe: "neutre" };
    }
    return { message: "✅ Air de bonne qualité (estimation).", classe: "ok" };
}

// ---------- Graphiques ----------
function creerGraphique(idCanvas, jeux, deuxAxes) {
    const echelles = {
        x: {
            type: "linear",
            ticks: { callback: (v) => heureCourte(v), maxTicksLimit: 8 }
        },
        y: { position: "left" }
    };
    if (deuxAxes) {
        echelles.y1 = { position: "right", grid: { drawOnChartArea: false } };
    }

    return new Chart(el(idCanvas), {
        type: "line",
        data: { datasets: jeux },
        options: {
            animation: false,
            parsing: false,
            normalized: true,
            maintainAspectRatio: false,
            interaction: { mode: "nearest", intersect: false },
            scales: echelles,
            plugins: {
                tooltip: {
                    callbacks: {
                        title: (items) => formaterDate(new Date(items[0].parsed.x * 1000))
                    }
                }
            }
        }
    });
}

const graphIndice = creerGraphique("graph-indice", [
    { label: "Indice (éq. CO₂ estimé)", data: [], borderColor: "#e67e22", borderWidth: 1.5, pointRadius: 0 },
    { label: "Seuil 800", data: [], borderColor: "#f39c12", borderDash: [6, 4], borderWidth: 1, pointRadius: 0 },
    { label: "Seuil 1000", data: [], borderColor: "#e74c3c", borderDash: [6, 4], borderWidth: 1, pointRadius: 0 }
], false);

const graphTemp = creerGraphique("graph-temp", [
    { label: "Température (°C)", data: [], borderColor: "#e74c3c", borderWidth: 1.5, pointRadius: 0, yAxisID: "y" },
    { label: "Humidité (%)", data: [], borderColor: "#3498db", borderWidth: 1.5, pointRadius: 0, yAxisID: "y1" }
], true);

// Série de points {x, y} ; la courbe est interrompue quand il manque des données
function construireSerie(champ) {
    const serie = [];
    let precedent = null;
    for (const p of points) {
        if (precedent !== null && p.ts - precedent > SEUIL_TROU_S) {
            serie.push({ x: precedent + 1, y: null });
        }
        serie.push({ x: p.ts, y: p[champ] });
        precedent = p.ts;
    }
    return serie;
}

function ligneHorizontale(valeur) {
    if (points.length === 0) return [];
    return [
        { x: points[0].ts, y: valeur },
        { x: points[points.length - 1].ts, y: valeur }
    ];
}

function rendreGraphiques() {
    graphIndice.data.datasets[0].data = construireSerie("indiceGraph");
    graphIndice.data.datasets[1].data = ligneHorizontale(SEUIL_BONNE);
    graphIndice.data.datasets[2].data = ligneHorizontale(SEUIL_MOYENNE);
    graphIndice.update("none");

    graphTemp.data.datasets[0].data = construireSerie("temp");
    graphTemp.data.datasets[1].data = construireSerie("hum");
    graphTemp.update("none");
}

// ---------- Statistiques ----------
function statistiques(valeurs) {
    const v = valeurs.filter((x) => x !== null);
    if (v.length === 0) return null;
    const somme = v.reduce((a, b) => a + b, 0);
    return { min: Math.min(...v), moy: somme / v.length, max: Math.max(...v) };
}

function ligneStats(nom, s, decimales) {
    if (!s) return `<tr><td>${nom}</td><td>--</td><td>--</td><td>--</td></tr>`;
    return `<tr><td>${nom}</td><td>${s.min.toFixed(decimales)}</td><td>${s.moy.toFixed(decimales)}</td><td>${s.max.toFixed(decimales)}</td></tr>`;
}

function rendreStats() {
    const indices = points.map((p) => p.indiceGraph);
    const temperatures = points.map((p) => p.temp);
    const humidites = points.map((p) => p.hum);

    el("stats-corps").innerHTML =
        ligneStats("Indice (ppm éq. CO₂, hors chauffe)", statistiques(indices), 0) +
        ligneStats("Température (°C)", statistiques(temperatures), 1) +
        ligneStats("Humidité (%)", statistiques(humidites), 1);
}

// ---------- Affichage de la dernière mesure et de l'historique ----------
function afficherDerniere() {
    if (!derniere) return;
    const p = derniere;

    el("v-indice").textContent = afficherNombre(p.indice, 0);
    el("v-temp").textContent = afficherNombre(p.temp, 1);
    el("v-hum").textContent = afficherNombre(p.hum, 1);
    el("v-heure").textContent = formaterDate(p.date);

    const niveau = niveauQualite(p);
    el("v-qualite").textContent = niveau.libelle;
    el("v-qualite").className = "valeur petite qualite-" + niveau.classe;

    const m = p.m;
    if (m.source === "simule") {
        el("source").textContent = "⚠️ Donnée SIMULÉE (pas une mesure physique)";
        el("source").className = "simule";
    } else if (m.source === "reel") {
        el("source").textContent = "Source : mesure réelle des capteurs";
        el("source").className = "reel";
    } else {
        el("source").textContent = "Source : non indiquée (ancienne mesure)";
        el("source").className = "inconnue";
    }

    el("details").textContent =
        `MQ-135 : valeur brute ${afficherNombre(m.mq_brut, 0)} | résistance ${afficherNombre(m.mq_resistance, 2)} kΩ`
        + ` | Rs/R0 ${afficherNombre(nombre(m.mq_resistance) / RZERO, 3)} (R0 = ${RZERO})`;

    const { message, classe } = genererAlerte(p);
    el("alerte").textContent = message;
    el("alerte").className = classe;
}

function rendreHistorique() {
    const liste = el("historique");
    liste.innerHTML = "";
    points.slice(-10).reverse().forEach((p) => {
        const niveau = niveauQualite(p);
        let texte = `${formaterDate(p.date)} | Indice : ${afficherNombre(p.indice, 0)} ppm (est.)`
            + ` | Temp : ${afficherNombre(p.temp, 1)}°C`
            + ` | Humidité : ${afficherNombre(p.hum, 1)}%`
            + ` | ${niveau.libelle}`;
        if (p.m.source === "simule") texte += " | SIMULÉE";
        const li = document.createElement("li");
        li.textContent = texte;
        liste.appendChild(li);
    });
}

// Regroupe les mises à jour : un seul affichage toutes les 400 ms
function planifierRendu() {
    if (minuteur) return;
    minuteur = setTimeout(() => {
        minuteur = null;
        afficherDerniere();
        rendreHistorique();
        rendreGraphiques();
        rendreStats();
        mettreAJourStatut();
    }, 400);
}

// ---------- Statut du capteur ----------
function mettreAJourStatut() {
    const statut = el("statut");
    if (!derniere) {
        statut.textContent = "En attente de données...";
        statut.className = "attente";
        return;
    }
    const age = Date.now() - derniere.date.getTime();
    if (age > DELAI_HORS_LIGNE_MS) {
        statut.textContent = "🔴 Capteur hors ligne (dernière mesure il y a " + formaterDuree(age) + ")";
        statut.className = "hors-ligne";
    } else {
        statut.textContent = "🟢 Capteur en ligne";
        statut.className = "en-ligne";
    }
}

// ---------- Écoute de Firebase ----------
function demarrer(plage) {
    if (arreter) arreter();
    points = [];
    plageActuelle = plage;

    document.querySelectorAll(".plage").forEach((bouton) => {
        bouton.classList.toggle("actif", bouton.dataset.plage === plage);
    });

    const requete = query(mesuresRef, limitToLast(PLAGES[plage]));
    arreter = onChildAdded(requete, (donnee) => {
        const m = donnee.val();
        const date = lireDate(m);
        if (!date) return;     // mesure sans date valide : ignorée

        const indice = calculerIndice(m);
        const chauffe = m.chauffe === true;
        const p = {
            ts: date.getTime() / 1000,
            date: date,
            m: m,
            indice: indice,
            indiceGraph: chauffe ? null : indice,
            temp: nombre(m.temperature),
            hum: nombre(m.humidite),
            chauffe: chauffe
        };

        points.push(p);
        if (points.length > PLAGES[plageActuelle]) points.shift();
        derniere = p;
        planifierRendu();
    });
}

document.querySelectorAll(".plage").forEach((bouton) => {
    bouton.addEventListener("click", () => demarrer(bouton.dataset.plage));
});

setInterval(mettreAJourStatut, 15000);
demarrer("1h");