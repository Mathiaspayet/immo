// ====================================================================
//  identifier.js — F2 : retrouver un bien depuis les chiffres d'une annonce.
//
//  L'écran affiche TOUJOURS trois choses, dans cet ordre :
//    1. l'entonnoir — combien de logements passent chaque critère seul,
//       puis en cumulé ;
//    2. le diagnostic, quand l'entonnoir se ferme ;
//    3. le classement complet, dont rien n'a été éliminé.
//
//  C'est l'exigence centrale du CDC F2 : ne jamais éliminer sans expliquer.
// ====================================================================

import { api } from "./api.js";
import { ouvrirFiche } from "./fiche.js";
import { auTermeDeLImport } from "./import.js";
import { communeCourante, surCommunePrete } from "./parcours.js";
import {
  $, afficherErreur, dateFr, echapper, entierFr, etiquetteHtml, euroFr, liensExternes,
  masquerErreur, mesure, nombreFr, precisFr,
} from "./format.js";

// Les critères, tels qu'on les nomme à l'écran plutôt que dans la base.
const NOMS_CRITERES = {
  surface: "surface", conso_ep: "énergie ép.", conso_ef: "énergie éf.", ges: "GES",
  terrain: "terrain",
};

function lireFormulaire() {
  // Un champ vide est ignoré ; un champ illisible ne doit pas l'être.
  // « 1O » pour 10 partait en NaN, que le serveur recevait comme « rien
  // de saisi » : le critère disparaissait sans un mot.
  const illisibles = [];
  const valeur = (identifiant) => {
    const champ = $(identifiant);
    const brut = champ.value.trim();
    if (brut === "") return null;
    const nombre = Number(brut.replace(",", "."));
    if (!Number.isFinite(nombre)) {
      const libelle = document.querySelector(`label[for="${champ.id}"]`);
      illisibles.push(`${libelle ? libelle.textContent.trim() : champ.id} : « ${brut} »`);
      return null;
    }
    return nombre;
  };
  // Sans DPE : la surface et le terrain, rien d'autre — les champs du DPE
  // sont masqués, mais un chiffre saisi avant de cocher y resterait.
  if ($("#i-sans-dpe").checked) {
    return {
      illisibles,
      sans_dpe: true,
      criteres: { surface: valeur("#i-surface"), terrain: valeur("#i-terrain") },
      tolerances: { terrain: valeur("#i-tol-terrain") ?? undefined },
      filtres: { code_insee: communeCourante()?.code_insee ?? "" },
    };
  }
  return {
    illisibles,
    criteres: {
      surface: valeur("#i-surface"),
      terrain: valeur("#i-terrain"),
      conso_ep: valeur("#i-conso-ep"),
      conso_ef: valeur("#i-conso-ef"),
      ges: valeur("#i-ges"),
      etiquette_dpe: $("#i-etiquette-dpe").value,
      etiquette_ges: $("#i-etiquette-ges").value,
    },
    tolerances: {
      surface: valeur("#i-tol-surface") ?? undefined,
      conso: valeur("#i-tol-conso") ?? undefined,
      ges: valeur("#i-tol-ges") ?? undefined,
      terrain: valeur("#i-tol-terrain") ?? undefined,
    },
    filtres: {
      // La commune vient du parcours : on l'a choisie avant d'arriver ici.
      code_insee: communeCourante()?.code_insee ?? "",
      type_batiment: $("#i-type").value,
    },
  };
}

/** L'entonnoir : une ligne par critère, avec la barre du cumul. */
function dessinerEntonnoir(reponse) {
  const { entonnoir, examines } = reponse;
  if (!entonnoir.length) {
    $("#entonnoir").innerHTML = "";
    return;
  }

  const lignes = entonnoir.map((etape) => {
    // Échelle logarithmique : un cumul de 1 sur 4 000 doit rester visible.
    // En proportion directe, la barre ferait moins d'un pixel et la lecture
    // de l'entonnoir — son objet même — serait perdue.
    const part = examines
      ? Math.max(2, (Math.log1p(etape.cumules) / Math.log1p(examines)) * 100)
      : 0;
    // Le terrain se tolère en pourcentage : c'est ce qu'on a saisi.
    const marge = etape.tolerance_pct != null
      ? `${nombreFr.format(etape.tolerance_pct)} %`
      : nombreFr.format(etape.tolerance);
    const vise = etape.tolerance_texte
      ? `${nombreFr.format(etape.attendu)} ${etape.unite} ± ${echapper(etape.tolerance_texte)}`
      : etape.tolerance
        ? `${nombreFr.format(etape.attendu)} ${etape.unite} ± ${marge}`
        : echapper(etape.attendu);
    // Un critère que la base renseigne peu ne prouve pas grand-chose.
    const rare = etape.renseignes < examines / 2;
    return `
      <tr>
        <td>${echapper(etape.libelle)}</td>
        <td class="donnee">${vise}</td>
        <td class="donnee">${entierFr.format(etape.seuls)}</td>
        <td class="donnee ${etape.cumules === 0 ? "cumul-vide" : ""}">${entierFr.format(etape.cumules)}</td>
        <td class="barre-cellule">
          <span class="barre" style="width:${part}%"></span>
        </td>
        <td class="donnee ${rare ? "rare" : ""}" title="Logements pour lesquels la base renseigne ce critère">
          ${entierFr.format(etape.renseignes)}
        </td>
      </tr>`;
  }).join("");

  $("#entonnoir").innerHTML = `
    <h2>Entonnoir</h2>
    <p class="explication">
      ${entierFr.format(examines)} logements examinés. « Seul » compte ceux qui
      satisfont le critère pris isolément, « cumulé » ceux qui satisfont aussi
      tous les critères précédents. Un cumul qui tombe à zéro désigne le chiffre
      de l'annonce à suspecter.
    </p>
    <div class="cadre-defilant"><table class="entonnoir">
      <tr>
        <th>Critère</th><th>Visé</th><th>Seul</th><th>Cumulé</th><th></th>
        <th>Renseigné</th>
      </tr>
      ${lignes}
    </table></div>`;
}

function gabaritCandidat(bien, rang) {
  const detail = Object.entries(bien.ecarts || {}).map(([critere, ecart]) => {
    if (typeof ecart === "boolean") {
      return `<span class="ecart ${ecart ? "ecart-bon" : "ecart-mauvais"}">
                ${echapper(critere.replace("etiquette_", "classe "))} ${ecart ? "✓" : "✗"}
              </span>`;
    }
    if (ecart === null) {
      return `<span class="ecart ecart-absent">${echapper(NOMS_CRITERES[critere] || critere)} non renseigné</span>`;
    }
    const classe = ecart <= 1 ? "ecart-bon" : ecart <= 3 ? "ecart-moyen" : "ecart-mauvais";
    return `<span class="ecart ${classe}">${echapper(NOMS_CRITERES[critere] || critere)} ${nombreFr.format(ecart)}×</span>`;
  }).join("");

  return `
  <article class="releve candidat">
    <div class="releve-tete">
      <span class="rang donnee">${rang}</span>
      <span class="score donnee">écart moyen ${bien.ecart_moyen == null ? "—" : precisFr.format(bien.ecart_moyen)}</span>
      ${bien.zone ? `<span class="secteur">${echapper(bien.zone)}</span>` : ""}
      <span>${bien.date_etablissement ? echapper(dateFr(bien.date_etablissement)) : ""}</span>
    </div>
    <h3 class="adresse">${echapper(bien.adresse || "Adresse absente de la base")}</h3>
    <dl class="mesures">
      ${mesure("surface", bien.surface_habitable, "m²")}
      ${mesure("terrain", bien.terrain_m2, "m²", entierFr)}
      <div><dt>classe</dt><dd>${etiquetteHtml(bien.etiquette_dpe)}</dd></div>
      <div><dt>classe GES</dt><dd>${etiquetteHtml(bien.etiquette_ges)}</dd></div>
      ${mesure("énergie ép.", bien.conso_ep_m2, "kWh/m²", entierFr)}
      ${mesure("énergie éf.", bien.conso_ef_m2, "kWh/m²", entierFr)}
      ${mesure("GES", bien.ges_m2, "kg/m²", nombreFr)}
    </dl>
    <div class="ecarts">${detail}</div>
    <div class="liens">
      <button type="button" class="bouton-lien" data-fiche="${echapper(bien.n_dpe)}">Fiche du bien</button>
      ${liensExternes(bien)}
      <span class="reference donnee">${echapper(bien.n_dpe)}</span>
    </div>
  </article>`;
}

// D'où vient la surface habitable d'une parcelle, dit en clair.
const ORIGINES_SURFACE = {
  vente: "surface de la vente",
  diagnostic: "surface du diagnostic présent sur la parcelle",
  emprise: "estimée d'après l'emprise au sol — approximative",
};

function gabaritParcelle(parcelle, rang) {
  const reference = `parcelle ${parcelle.section || ""} ${Number(parcelle.numero) || parcelle.numero || ""}`.trim();
  const detail = Object.entries(parcelle.ecarts || {}).map(([critere, ecart]) => {
    if (ecart === null) {
      return `<span class="ecart ecart-absent">${echapper(NOMS_CRITERES[critere] || critere)} inconnu</span>`;
    }
    const classe = ecart <= 1 ? "ecart-bon" : ecart <= 3 ? "ecart-moyen" : "ecart-mauvais";
    // Une surface estimée ajoute son incertitude à la moyenne : on le montre.
    const incertitude = critere === "surface" && parcelle.incertitude_surface
      ? ` +${nombreFr.format(parcelle.incertitude_surface)} estimée` : "";
    return `<span class="ecart ${classe}">${echapper(NOMS_CRITERES[critere] || critere)} ${nombreFr.format(ecart)}×${incertitude}</span>`;
  }).join("");
  const vente = parcelle.vente
    ? `<div><dt>vendue</dt><dd>${dateFr(parcelle.vente.date)}${parcelle.vente.prix
        ? ` · ${euroFr.format(parcelle.vente.prix)}` : ""}</dd></div>`
    : "";

  return `
  <article class="releve candidat">
    <div class="releve-tete">
      <span class="rang donnee">${rang}</span>
      <span class="score donnee">écart moyen ${precisFr.format(parcelle.ecart_moyen)}</span>
      <span>${echapper(reference)}</span>
      ${parcelle.diagnostics ? `<span>${entierFr.format(parcelle.diagnostics)} diagnostic(s)</span>` : ""}
    </div>
    <h3 class="adresse">${echapper(parcelle.adresse || `Adresse inconnue — ${reference}`)}</h3>
    <dl class="mesures">
      ${mesure("terrain", parcelle.terrain_m2, "m²", entierFr)}
      ${mesure("surface", parcelle.surface_m2, "m²", entierFr)}
      ${mesure("emprise au sol", parcelle.emprise_batie_m2, "m²", entierFr)}
      ${mesure("bâtiments", parcelle.nb_batiments, "", entierFr)}
      ${vente}
    </dl>
    <p class="explication">
      Surface&nbsp;: ${echapper(ORIGINES_SURFACE[parcelle.origine_surface] || "inconnue")}.
      ${parcelle.origine_terrain === "vente"
        ? "Terrain&nbsp;: celui de la vente, qui comptait plusieurs parcelles." : ""}
    </p>
    <div class="ecarts">${detail}</div>
    <div class="liens">
      <button type="button" class="bouton-lien" data-parcelle="${echapper(parcelle.parcelle_id)}">Fiche du lieu</button>
      ${liensExternes(parcelle)}
      <span class="reference donnee">${echapper(parcelle.parcelle_id)}</span>
    </div>
  </article>`;
}

function dessinerResultats(reponse) {
  const boite = $("#resultats-identification");

  if (reponse.diagnostic) {
    $("#diagnostic-identification").innerHTML =
      `<p class="message message-travail">${echapper(reponse.diagnostic)}</p>`;
  } else {
    $("#diagnostic-identification").innerHTML = "";
  }

  if (!reponse.resultats.length) {
    boite.innerHTML = `
      <div class="vide">
        <h3>Rien à classer</h3>
        <p>Aucun logement du périmètre ne renseigne les critères saisis.
           Élargissez la commune, ou saisissez un autre chiffre de l'annonce.</p>
      </div>`;
    return;
  }

  const parcelles = reponse.mode === "parcelles";
  boite.innerHTML =
    `<h2>Classement</h2>
     <p class="explication">
       ${parcelles
         ? `${entierFr.format(reponse.classes)} parcelles classées par écart moyen,
            exprimé en nombre de tolérances&nbsp;; le terrain compte double, et
            une surface seulement estimée y ajoute une demi-tolérance.`
         : `${entierFr.format(reponse.classes)} logements classés par écart moyen,
            exprimé en nombre de tolérances.`}
       Aucun n'a été éliminé : le bon candidat peut se trouver sous un écart
       supérieur à 1 si l'annonce arrondit. Un critère que la base ne renseigne
       pas y compte pour une tolérance : ni pour, ni contre.
     </p>` +
    reponse.resultats.map((bien, index) => (parcelles
      ? gabaritParcelle(bien, index + 1) : gabaritCandidat(bien, index + 1))).join("");

  // Le retour de la fiche ramène ici, pas sur la carte.
  boite.querySelectorAll("[data-fiche]").forEach((bouton) => {
    bouton.addEventListener("click",
      () => ouvrirFiche({ n_dpe: bouton.dataset.fiche, retour: "identifier" }));
  });
  boite.querySelectorAll("[data-parcelle]").forEach((bouton) => {
    bouton.addEventListener("click",
      () => ouvrirFiche({ parcelle_id: bouton.dataset.parcelle, retour: "identifier" }));
  });
}

let derniereRecherche = null;

async function chercher() {
  masquerErreur();
  const { illisibles, ...corps } = lireFormulaire();
  if (illisibles.length) {
    afficherErreur("Chiffre illisible.",
      `${illisibles.join(" · ")} — un nombre est attendu, avec ou sans virgule.`);
    return;
  }

  // Sans le moindre chiffre, le classement n'a rien pour classer : il
  // rendrait les logements dans l'ordre de la base, ce qui ressemble à un
  // résultat sans en être un. On le dit plutôt que de le laisser croire.
  const renseignes = Object.values(corps.criteres)
    .filter((v) => v !== null && v !== "").length;
  if (renseignes === 0) {
    afficherErreur("Aucun chiffre à comparer.", corps.sans_dpe
      ? "Renseignez le terrain, la surface habitable, ou les deux."
      : "Renseignez au moins l'énergie primaire ou les émissions GES — " +
        "les deux que toute annonce donne.");
    return;
  }

  derniereRecherche = corps;
  const bouton = $("#i-chercher");
  bouton.disabled = true;
  bouton.textContent = "Recherche…";

  try {
    const reponse = await api.identifier(corps);
    dessinerEntonnoir(reponse);
    dessinerResultats(reponse);
  } catch (erreur) {
    afficherErreur("La recherche a échoué.", erreur.message);
  } finally {
    bouton.disabled = false;
    bouton.textContent = "Chercher";
  }
}

/** Montre les champs du mode choisi ; le classement affiché était celui de l'autre. */
function basculerSansDpe() {
  const sansDpe = $("#i-sans-dpe").checked;
  document.querySelectorAll("#vue-identifier [data-avec-dpe]")
    .forEach((element) => { element.hidden = sansDpe; });
  document.querySelectorAll("#vue-identifier [data-sans-dpe]")
    .forEach((element) => { element.hidden = !sansDpe; });
  derniereRecherche = null;
  $("#entonnoir").innerHTML = "";
  $("#diagnostic-identification").innerHTML = "";
  $("#resultats-identification").innerHTML = "";
}

export function initialiserIdentification() {
  $("#i-sans-dpe").addEventListener("change", basculerSansDpe);

  // Une moisson qui aboutit pendant qu'on consulte le classement le rend
  // caduc : on le rejoue, mais seulement si une recherche a déjà eu lieu.
  auTermeDeLImport(() => { if (derniereRecherche) chercher(); });

  $("#formulaire-identification").addEventListener("submit", (evenement) => {
    evenement.preventDefault();
    chercher();
  });
  $("#i-effacer").addEventListener("click", () => {
    $("#formulaire-identification").reset();
    basculerSansDpe();
    $("#entonnoir").innerHTML = "";
    $("#diagnostic-identification").innerHTML = "";
    $("#resultats-identification").innerHTML = "";
  });

  // Les tolérances par défaut viennent des réglages.
  api.reglages().then(({ reglages }) => {
    $("#i-tol-surface").placeholder = reglages.tolerances.surface;
    $("#i-tol-conso").placeholder = reglages.tolerances.conso;
    $("#i-tol-ges").placeholder = reglages.tolerances.ges;
  }).catch(() => { /* les tolérances du serveur s'appliqueront */ });

  // Changer de commune vide le classement précédent : il portait sur
  // d'autres logements.
  surCommunePrete(() => {
    derniereRecherche = null;
    $("#entonnoir").innerHTML = "";
    $("#diagnostic-identification").innerHTML = "";
    $("#resultats-identification").innerHTML = "";
  });
}
