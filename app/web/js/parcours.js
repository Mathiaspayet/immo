// ====================================================================
//  parcours.js — Le chemin de l'utilisateur.
//
//      accueil  →  commune  →  résultats
//
//  L'intention d'abord — regarder les DPE récents, ou identifier un bien
//  depuis une annonce — puis la commune, puis les résultats. La commune ne
//  se déclare nulle part : on la choisit dans le parcours, et l'application
//  va chercher ses diagnostics si elle ne les a pas.
// ====================================================================

import { api } from "./api.js";
import {
  $, afficherErreur, afficherTravail, debounce, echapper, entierFr,
  masquerErreur, masquerTravail,
} from "./format.js";
import { auProchainTerme, auTermeDeLImport, suivreImport } from "./import.js";
import { changerVue } from "./navigation.js";

const parcours = { intention: null, commune: null };
const abonnes = new Set();

export function communeCourante() { return parcours.commune; }
/** Prévenu quand une commune est choisie et prête à être consultée. */
export function surCommunePrete(rappel) { abonnes.add(rappel); }

const LIBELLES = {
  identifier: "Identifier un bien",
  carte: "Explorer la carte",
};

// La carte d'exploration a besoin du parcellaire et des ventes, qui
// arrivent ensemble : un second téléchargement. L'identification aussi :
// le terrain d'une annonce se compare à la parcelle du diagnostic.
const BESOIN = { carte: "cadastre", identifier: "cadastre" };

const QUESTIONS = {
  identifier: "Identifier un bien de quelle commune&nbsp;?",
  carte: "Explorer la carte de quelle commune&nbsp;?",
};

// --------------------------------------------------------------------
//  Étape 1 — l'intention
// --------------------------------------------------------------------

function choisirIntention(intention) {
  parcours.intention = intention;
  $("#question-commune").innerHTML =
    QUESTIONS[intention] || "Sur quelle commune&nbsp;?";
  changerVue("commune");
  $("#recherche-commune").focus();
  chargerCommunesConnues();
}

// --------------------------------------------------------------------
//  Étape 2 — la commune
// --------------------------------------------------------------------

function gabaritCommune(commune, deja) {
  const detail = [
    commune.departement,
    commune.population ? `${entierFr.format(commune.population)} hab.` : null,
    commune.code_postal,
  ].filter(Boolean).join(" · ");

  const etat = commune.en_cache || deja
    ? `<span class="pastille">${entierFr.format(commune.dpe || 0)} DPE en cache</span>`
    : '<span class="pastille pastille-a-chercher">à télécharger</span>';

  return `
    <li>
      <button type="button" class="commune" data-insee="${echapper(commune.code_insee)}"
              data-nom="${echapper(commune.nom)}">
        <span class="commune-nom">${echapper(commune.nom)}</span>
        <span class="commune-detail">${echapper(detail)}</span>
        ${etat}
      </button>
    </li>`;
}

function brancherChoix(racine) {
  racine.querySelectorAll("[data-insee]").forEach((bouton) => {
    bouton.addEventListener("click", () =>
      choisirCommune({ code_insee: bouton.dataset.insee, nom: bouton.dataset.nom }, bouton));
  });
}

/**
 * Montre, sur le bouton même, que le clic a été pris.
 *
 * Le serveur répond vite d'ordinaire, mais pas toujours : il lit au
 * passage la mairie de la commune, et le NAS n'est pas une machine de
 * course. Rien ne bougeait pendant ce temps — on ne savait pas si le clic
 * avait porté, et l'on recliquait.
 */
function marquerLeChoix(bouton, encours) {
  document.querySelectorAll(".commune[data-insee]").forEach((autre) => {
    autre.disabled = encours;
  });
  if (!bouton) return;
  bouton.setAttribute("aria-busy", String(encours));
  const pastille = bouton.querySelector(".pastille");
  if (!pastille) return;
  if (encours) {
    pastille.dataset.avant = pastille.textContent;
    pastille.textContent = "ouverture…";
  } else if (pastille.dataset.avant) {
    pastille.textContent = pastille.dataset.avant;
  }
}

async function chercherCommunes(texte) {
  const liste = $("#resultats-commune");
  if (texte.trim().length < 2) {
    liste.innerHTML = "";
    return;
  }

  try {
    const { communes } = await api.chercherCommunes(texte);
    liste.innerHTML = communes.length
      ? communes.map((c) => gabaritCommune(c, false)).join("")
      : `<li class="vide-court">Aucune commune ne correspond à « ${echapper(texte)} ».</li>`;
    brancherChoix(liste);
  } catch (erreur) {
    liste.innerHTML =
      '<li class="vide-court">La recherche de communes est indisponible. ' +
      "Vérifiez la connexion du NAS, ou choisissez une commune déjà consultée.</li>";
  }
}

/** Les communes déjà en cache : un clic, pas de téléchargement. */
async function chargerCommunesConnues() {
  const boite = $("#communes-connues");
  try {
    const { communes } = await api.communes();
    if (!communes.length) {
      boite.innerHTML = "";
      return;
    }
    boite.innerHTML =
      "<h3>Déjà consultées</h3>" +
      '<ul class="liste-communes">' +
      communes.map((c) => gabaritCommune({ ...c, en_cache: true }, true)).join("") +
      "</ul>";
    brancherChoix(boite);
  } catch (_) {
    boite.innerHTML = "";
  }
}

// --------------------------------------------------------------------
//  Étape 3 — les résultats
// --------------------------------------------------------------------

async function choisirCommune(commune, bouton = null) {
  masquerErreur();
  parcours.commune = commune;

  const besoin = BESOIN[parcours.intention] || "dpe";

  marquerLeChoix(bouton, true);
  afficherTravail(`Ouverture de ${commune.nom}…`);
  let etat;
  try {
    etat = await api.preparerCommune(commune.code_insee, besoin);
  } catch (erreur) {
    masquerTravail();
    afficherErreur(`Impossible de préparer ${commune.nom}.`, erreur.message);
    return;
  } finally {
    marquerLeChoix(bouton, false);
  }

  if (!etat.lance) {
    afficherResultats();
    return;
  }

  // Rien à montrer tant que la première moisson n'a pas abouti — ni les
  // DPE, ni le cadastre. Une simple mise à jour, elle, se fait derrière
  // pendant qu'on consulte ce qui est déjà là.
  const premiere = etat.raison === "jamais_moissonnee"
                   || etat.raison === "cadastre_manquant";
  afficherTravail(premiere
    ? (etat.raison === "cadastre_manquant"
        ? `Téléchargement du cadastre de ${commune.nom}…`
        : `Téléchargement des diagnostics de ${commune.nom}…`)
    : `${commune.nom} — mise à jour en cours…`);
  suivreImport();

  if (premiere) {
    $("#vue-commune").querySelector(".liste-communes").innerHTML = "";
    auProchainTerme(afficherResultats);
  } else {
    afficherResultats();
  }
}

/**
 * Se rendre sur une commune depuis un autre écran — la carte, quand le
 * GPS nous place ailleurs.
 *
 * On repasse par le MÊME chemin que le choix manuel : c'est lui qui sait
 * moissonner ce qui manque, montrer l'avancement et prévenir les écrans
 * quand c'est prêt. Une commune qu'on n'a jamais consultée se télécharge
 * donc ici comme ailleurs, sans code en double.
 */
export function allerALaCommune(commune) {
  return choisirCommune(commune);
}


function afficherResultats() {
  masquerTravail();
  changerVue(parcours.intention || "carte");
  dessinerContexte();
  for (const rappel of abonnes) {
    // Un écran fautif n'en bloque pas un autre — mais son erreur doit se
    // VOIR. Ce catch muet a caché pendant des semaines un appel à une
    // fonction qui n'existait pas : l'écran Veille s'ouvrait vide, sans
    // rien dans la console pour le dire.
    try {
      rappel(parcours.commune);
    } catch (erreur) {
      console.error("un abonné au parcours a échoué :", erreur);
    }
  }
}

/** La barre qui rappelle où l'on est, et permet d'en changer. */
/** Ramène au choix de la commune, et prépare cet écran. */
export function choisirUneAutreCommune() {
  changerVue("commune");
  chargerCommunesConnues();
  $("#recherche-commune").focus();
}

/**
 * Affiche la commune en cours : dans l'en-tête, et sur l'écran
 * d'identification.
 *
 * L'en-tête est une ligne qui EXISTE DÉJÀ, sous le titre. La carte
 * portait en plus un bandeau entier — intention, commune, compte, bouton
 * — qui répétait ce que l'écran disait et mangeait une rangée de haut sur
 * un écran dont tout l'intérêt est la hauteur de la carte.
 */
export function dessinerContexte(informations = {}) {
  const commune = parcours.commune;
  if (!commune) return;

  const compte = informations.dpe != null
    ? ` · <span class="donnee">${entierFr.format(informations.dpe)}</span> DPE`
    : "";

  // Le sous-titre annonce l'écran ; la ligne de commune dit la même chose
  // en plus précis. Dès qu'une commune est choisie, la première n'apprend
  // plus rien et ne fait que pousser la carte vers le bas.
  const sousTitre = $("#sous-titre");
  if (sousTitre) sousTitre.hidden = true;

  const entete = $("#commune-entete");
  if (entete) {
    entete.innerHTML =
      `<span class="contexte-commune">${echapper(commune.nom)}</span>${compte} `
      + '<button type="button" class="bouton-lien" data-changer>changer</button>';
    entete.hidden = false;
    entete.querySelector("[data-changer]")
      .addEventListener("click", choisirUneAutreCommune);
  }

  const boite = $("#contexte-identifier");
  if (!boite) return;
  boite.innerHTML = `
    <span class="contexte-intention">${echapper(LIBELLES[parcours.intention] || "")}</span>
    <span class="contexte-commune">${echapper(commune.nom)}</span>${compte}
    <button type="button" class="bouton-lien" data-changer>Changer de commune</button>`;
  boite.querySelector("[data-changer]")
    .addEventListener("click", choisirUneAutreCommune);
}

// --------------------------------------------------------------------
//  Mise en route
// --------------------------------------------------------------------

export function initialiserParcours() {
  document.querySelectorAll("[data-intention]").forEach((carte) => {
    carte.addEventListener("click", () => choisirIntention(carte.dataset.intention));
  });

  $("#recherche-commune").addEventListener("input",
    debounce((evenement) => chercherCommunes(evenement.target.value), 280));

  // Entrée sur le premier résultat : on ne fait pas cliquer pour rien.
  $("#recherche-commune").addEventListener("keydown", (evenement) => {
    if (evenement.key !== "Enter") return;
    evenement.preventDefault();
    const premier = $("#resultats-commune").querySelector("[data-insee]");
    if (premier) premier.click();
  });

  // Une moisson qui aboutit change le contenu du cache.
  auTermeDeLImport(() => {
    if (!$("#vue-commune").hidden) chargerCommunesConnues();
  });

  changerVue("accueil");
}
