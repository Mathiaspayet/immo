# -*- coding: utf-8 -*-
"""
identification.py — F2 : retrouver un bien a partir des chiffres d'une annonce.

Toute maison mise en vente a un DPE, et la base de l'ADEME est publique
AVEC l'adresse. En saisissant la surface et les consommations lues sur
l'annonce, on retrouve donc l'adresse du bien.

LE PRINCIPE, ET IL EST IMPORTANT : on n'elimine personne. On NOTE tout le
monde et on classe. Une annonce arrondit les surfaces, recopie parfois un
chiffre de travers ; un filtre strict ferait disparaitre le bon logement
sans que rien ne l'explique.

D'ou l'entonnoir : pour chaque critere pris isolement, combien de logements
tombent dans la tolerance, puis combien y restent en cumulant. C'est ce qui
montre immediatement quel chiffre de l'annonce pose probleme (CDC F2).

Repris de scripts_existants/dpe_recherche.py.
"""

import logging

from app.base import reglages
from app.base.connexion import connexion
from app.metier.valeurs import nombre as _nombre

logger = logging.getLogger(__name__)

COLONNES = [
    "n_dpe", "adresse", "commune", "code_postal", "latitude", "longitude",
    "zone", "date_etablissement", "surface_habitable", "type_batiment",
    "etiquette_dpe", "etiquette_ges", "conso_ep_m2", "conso_ef_m2", "ges_m2",
    "cout_annuel", "annee_construction", "n_dpe_remplace", "jeu_de_donnees",
]

# (critere saisi, colonne en base, cle de tolerance, unite, libelle)
CRITERES_NUMERIQUES = [
    ("surface", "surface_habitable", "surface", "m²", "surface habitable"),
    ("conso_ep", "conso_ep_m2", "conso", "kWh/m² ép.", "énergie primaire"),
    ("conso_ef", "conso_ef_m2", "conso", "kWh/m² éf.", "énergie finale"),
    ("ges", "ges_m2", "ges", "kgCO₂/m²", "émissions GES"),
    ("terrain", "terrain_m2", "terrain", "m²", "terrain"),
]

# Le TERRAIN de l'annonce se compare a la parcelle cadastrale ou se trouve
# le diagnostic. Presque toute annonce de maison le donne, et il separe
# bien : le diagnostic, lui, ne le connait pas — c'est le cadastre qui le
# dit.
#
# Sa tolerance est RELATIVE, en pourcentage : une annonce arrondit un
# terrain de 905 m² a « environ 900 », un de 4 870 a « pres de 5 000 ».
# Une marge fixe serait trop large pour l'un ou trop etroite pour l'autre.
# 10 % couvre l'arrondi a la centaine des terrains courants.
#
# Ce que la parcelle ne dit pas : un terrain fait de deux parcelles — la
# maison sur l'une, le jardin sur l'autre — y parait plus petit. Le
# classement n'eliminant personne, le bien reste dans la liste, plus bas.
TOLERANCE_TERRAIN_PCT = 10.0

CRITERES_ETIQUETTES = [
    ("etiquette_dpe", "etiquette_dpe", "classe énergie"),
    ("etiquette_ges", "etiquette_ges", "classe GES"),
]

# Ce que vaut, dans le classement, un critere que la base ne renseigne pas
# pour un logement : une tolerance — ni pour, ni contre.
#
# Il ne comptait pour rien : l'ecart moyen se calculait sur les seuls
# criteres renseignes. Un vieux diagnostic vierge de toute consommation,
# mais de 125 m² tout rond, affichait donc un ecart de ZERO et passait
# devant le seul logement qui collait aux trois chiffres de l'annonce —
# 122,2 m², dans la tolerance, donc a 0,31. Mesure sur Mimizan, annonce du
# 18 rue des Ecoles : 125 m², 511 kWh, 19 kg.
#
# A une tolerance, un logement renseigne et conforme sur tout reste devant
# lui ; lui-meme reste devant un logement renseigne mais hors tolerance.
ECART_SI_ABSENT = 1.0

LIBELLES_TOLERANCES = {"surface": "la surface", "conso": "la consommation", "ges": "le GES",
                       "terrain": "le terrain"}


def _candidats(filtres):
    """Tous les logements du perimetre, sans aucune elimination."""
    clauses, parametres = [], []
    # Voir metier/veille.py : le code INSEE prime sur le nom, qui varie
    # d'une base ADEME a l'autre.
    if filtres.get("code_insee"):
        clauses.append("d.code_insee = ?")
        parametres.append(str(filtres["code_insee"]))
    elif filtres.get("commune"):
        clauses.append("lower(d.commune) LIKE ?")
        parametres.append(f"%{str(filtres['commune']).lower()}%")
    if filtres.get("code_postal"):
        clauses.append("d.code_postal = ?")
        parametres.append(str(filtres["code_postal"]))
    # Comme l'ecran Veille : un type absent, ou le « Logement » de la base
    # d'avant juillet 2021 — qui ne distingue pas maison et appartement —,
    # n'ecarte pas le bien. Le filtre strict faisait disparaitre le DPE de
    # 2019 qu'une annonce cite, contre le principe meme de ce module.
    if filtres.get("type_batiment"):
        clauses.append("(lower(d.type_batiment) LIKE ? OR d.type_batiment IS NULL"
                       " OR trim(d.type_batiment) = '' OR lower(trim(d.type_batiment)) = 'logement')")
        parametres.append(f"%{str(filtres['type_batiment']).lower()}%")
    if filtres.get("jeu_de_donnees"):
        clauses.append("d.jeu_de_donnees = ?")
        parametres.append(filtres["jeu_de_donnees"])

    # Le terrain : la contenance de la parcelle ou se trouve le diagnostic,
    # telle que le cadastre la donne. Une parcelle retiree — divisee ou
    # fusionnee depuis — ne la donne plus.
    sql = (f"SELECT {', '.join('d.' + c for c in COLONNES)}, p.contenance_m2 AS terrain_m2"
           " FROM dpe d LEFT JOIN parcelle p"
           "   ON p.id = d.parcelle_carte AND p.retiree_le IS NULL"
           + (f" WHERE {' AND '.join(clauses)}" if clauses else ""))
    with connexion() as conn:
        return [dict(ligne) for ligne in conn.execute(sql, parametres)]


def _ecart(ligne, colonne, attendu, tolerance):
    """
    Ecart d'un logement sur un critere, exprime en nombre de tolerances.
    None si la base ne renseigne pas cette valeur — ce n'est pas un echec,
    c'est une information a afficher telle quelle.
    """
    valeur = _nombre(ligne.get(colonne))
    if valeur is None:
        return None
    return abs(valeur - attendu) / tolerance


def identifier(criteres, tolerances=None, filtres=None, combien=40):
    """
    Classe les logements par ressemblance avec les chiffres d'une annonce.

    Renvoie l'entonnoir, le classement, et de quoi comprendre l'un et
    l'autre. Aucune ligne n'est ecartee du classement pour cause d'ecart
    trop grand.
    """
    if not isinstance(criteres, dict):
        raise ValueError("Les critères doivent former un ensemble clé/valeur.")
    if tolerances is not None and not isinstance(tolerances, dict):
        raise ValueError("Les tolérances doivent former un ensemble clé/valeur.")
    if filtres is not None and not isinstance(filtres, dict):
        raise ValueError("Les filtres doivent former un ensemble clé/valeur.")

    parametres = reglages.tous()
    # Une tolerance laissee vide reprend celle des reglages.
    saisies = {cle: valeur for cle, valeur in (tolerances or {}).items()
               if valeur is not None and valeur != ""}
    tolerances = {**parametres["tolerances"], **saisies}
    filtres = filtres or {}

    # --- Criteres effectivement renseignes par l'utilisateur -----------
    # Un champ VIDE est ignore, c'est la regle. Un champ illisible ne l'est
    # pas : « 1O » pour 10 ferait disparaitre un critere sans rien dire, et
    # le classement paraitrait repondre a une question qu'on n'a pas posee.
    actifs, pourcentages = [], {}
    for cle, colonne, cle_tolerance, unite, libelle in CRITERES_NUMERIQUES:
        brut = criteres.get(cle)
        if brut is None or str(brut).strip() == "":
            continue
        attendu = _nombre(brut)
        if attendu is None or isinstance(brut, bool):
            raise ValueError(f"{libelle.capitalize()} : un nombre est attendu, pas « {brut} ».")
        # Une tolerance nulle exigerait l'egalite au centieme ; negative,
        # elle rendait tous les ecarts negatifs et tout le monde conforme.
        tolerance = _nombre(tolerances.get(cle_tolerance, TOLERANCE_TERRAIN_PCT
                                           if cle_tolerance == "terrain" else None))
        if tolerance is None or tolerance <= 0:
            raise ValueError(f"La tolérance sur {LIBELLES_TOLERANCES[cle_tolerance]} "
                             "doit être un nombre supérieur à zéro.")
        if cle_tolerance == "terrain":
            # En pourcentage du terrain annonce : ramenee ici en m².
            if attendu <= 0:
                raise ValueError("Terrain : une surface supérieure à zéro est attendue.")
            pourcentage, tolerance = tolerance, attendu * tolerance / 100
            pourcentages[cle] = pourcentage
        actifs.append((cle, colonne, attendu, tolerance, unite, libelle))

    etiquettes_actives = []
    for cle, colonne, libelle in CRITERES_ETIQUETTES:
        attendue = str(criteres.get(cle) or "").strip().upper()
        if attendue:
            etiquettes_actives.append((cle, colonne, attendue, libelle))

    lignes = _candidats(filtres)

    # --- Entonnoir : chaque critere seul, puis en cumule ---------------
    entonnoir = []
    cumules = list(lignes)

    for cle, colonne, attendu, tolerance, unite, libelle in actifs:
        seuls = [l for l in lignes
                 if (e := _ecart(l, colonne, attendu, tolerance)) is not None and e <= 1]
        cumules = [l for l in cumules
                   if (e := _ecart(l, colonne, attendu, tolerance)) is not None and e <= 1]
        entonnoir.append({
            "critere": cle,
            "libelle": libelle,
            "attendu": attendu,
            "tolerance": tolerance,
            # Le terrain se tolere en pourcentage : c'est ainsi qu'on l'affiche.
            "tolerance_pct": pourcentages.get(cle),
            "unite": unite,
            "seuls": len(seuls),
            "cumules": len(cumules),
            # Un critere que la base ne renseigne presque jamais ne prouve
            # rien : le dire evite de conclure a tort d'un entonnoir vide.
            "renseignes": sum(1 for l in lignes if _nombre(l.get(colonne)) is not None),
        })

    for cle, colonne, attendue, libelle in etiquettes_actives:
        seuls = [l for l in lignes
                 if str(l.get(colonne) or "").strip().upper() == attendue]
        cumules = [l for l in cumules
                   if str(l.get(colonne) or "").strip().upper() == attendue]
        entonnoir.append({
            "critere": cle,
            "libelle": libelle,
            "attendu": attendue,
            "tolerance": None,
            "unite": "",
            "seuls": len(seuls),
            "cumules": len(cumules),
            "renseignes": sum(1 for l in lignes if l.get(colonne)),
        })

    # --- Classement, sans elimination ----------------------------------
    notes = []
    for ligne in lignes:
        ecarts, total, renseignes = {}, 0.0, 0
        for cle, colonne, attendu, tolerance, _unite, _libelle in actifs:
            e = _ecart(ligne, colonne, attendu, tolerance)
            ecarts[cle] = None if e is None else round(e, 3)
            if e is not None:
                total += e
                renseignes += 1

        concordances = 0
        for cle, colonne, attendue, _libelle in etiquettes_actives:
            correspond = str(ligne.get(colonne) or "").strip().upper() == attendue
            ecarts[cle] = correspond
            concordances += correspond

        if actifs and renseignes == 0:
            continue      # rien de comparable sur cette ligne

        ligne = dict(ligne, ecarts=ecarts,
                     criteres_renseignes=renseignes,
                     etiquettes_concordantes=concordances)
        # La moyenne porte sur TOUS les criteres saisis : celui que la base
        # ne renseigne pas compte pour une tolerance (voir ECART_SI_ABSENT).
        absents = len(actifs) - renseignes
        ligne["ecart_moyen"] = (round((total + absents * ECART_SI_ABSENT) / len(actifs), 3)
                                if renseignes else None)
        notes.append(ligne)

    if actifs:
        # A egalite d'ecart, celui qui renseigne le plus de criteres passe
        # devant : un logement note sur un seul chiffre est moins probant.
        notes.sort(key=lambda l: (l["ecart_moyen"], -l["etiquettes_concordantes"],
                                  -l["criteres_renseignes"]))
    else:
        # Aucun chiffre saisi : on ne peut classer que sur les etiquettes.
        notes.sort(key=lambda l: (-l["etiquettes_concordantes"],
                                  str(l.get("date_etablissement") or ""), ),
                   reverse=False)

    return {
        # Ce qui a ETE compris, pas ce qui a ete envoye : c'est ce que
        # l'entonnoir et le classement ont reellement utilise.
        "criteres": {**{cle: attendu for cle, _c, attendu, _t, _u, _l in actifs},
                     **{cle: attendue for cle, _c, attendue, _l in etiquettes_actives}},
        "tolerances": {**{cle: _nombre(valeur) for cle, valeur in tolerances.items()
                          if cle in LIBELLES_TOLERANCES},
                       "terrain": _nombre(tolerances.get("terrain", TOLERANCE_TERRAIN_PCT))},
        "entonnoir": entonnoir,
        "examines": len(lignes),
        "classes": len(notes),
        "resultats": notes[:combien],
        "diagnostic": _diagnostic(entonnoir, lignes, actifs, etiquettes_actives, notes),
    }


def _diagnostic(entonnoir, lignes, actifs, etiquettes, notes):
    """
    Explication a afficher quand l'entonnoir se ferme.

    « Aucun résultat » n'est jamais une reponse suffisante (CDC 7). Et
    l'etape ou le cumul tombe a zero n'est pas forcement la coupable : elle
    peut simplement arriver apres un critere qui avait deja ecarte le bon
    logement. On regarde donc aussi sur quel critere le mieux classe
    s'ecarte le plus — c'est lui, le chiffre douteux de l'annonce.
    """
    if not lignes:
        return ("Le cache est vide pour ce périmètre. Choisissez la commune "
                "depuis l'accueil : ses diagnostics seront téléchargés.")
    if not actifs and not etiquettes:
        return ("Saisissez au moins un chiffre de l'annonce : surface, "
                "consommation ou émissions.")
    if not entonnoir or entonnoir[-1]["cumules"] > 0:
        return None

    phrases = []

    # 1. L'etape ou le cumul s'annule.
    precedent = len(lignes)
    for etape in entonnoir:
        if etape["cumules"] == 0 and precedent > 0:
            phrases.append(
                f"Aucun logement ne satisfait tous les critères à la fois : le "
                f"cumul s'annule sur « {etape['libelle']} », qui en retenait "
                f"pourtant {etape['seuls']} pris isolément.")
            if etape["renseignes"] < len(lignes) / 2:
                phrases.append(
                    f"Attention, la base ne renseigne ce critère que pour "
                    f"{etape['renseignes']} logement(s) sur {len(lignes)}.")
            break
        precedent = etape["cumules"]

    # 2. Le critere sur lequel le mieux classe s'ecarte le plus.
    if notes:
        meilleur = notes[0]
        pires = [(cle, valeur) for cle, valeur in meilleur["ecarts"].items()
                 if isinstance(valeur, (int, float)) and not isinstance(valeur, bool)]
        if pires:
            cle, ecart = max(pires, key=lambda couple: couple[1])
            reference = {c[0]: c for c in actifs}.get(cle)
            if reference and ecart > 1:
                _cle, colonne, attendu, tolerance, unite, libelle = reference
                observe = meilleur.get(colonne)
                phrases.append(
                    f"Le mieux classé — {meilleur.get('adresse') or meilleur['n_dpe']} — "
                    f"colle sur tout sauf « {libelle} » : {observe} {unite} en base "
                    f"contre {attendu} {unite} annoncés, soit {ecart:.1f} fois la "
                    f"tolérance. C'est ce chiffre de l'annonce qu'il faut suspecter.")

    phrases.append("Le classement ci-dessous reste valable : rien n'a été éliminé.")
    return " ".join(phrases)
