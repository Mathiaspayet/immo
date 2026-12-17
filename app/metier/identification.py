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
#
# Et elle suit la facon dont le chiffre est ECRIT : « 900 » est sans doute
# un arrondi — 10 % ; « 905 » est sans doute la contenance du cadastre,
# recopiee — 1,5 %. Une marge large pour un chiffre exact noyait la bonne
# parcelle parmi des centaines d'autres a peu pres aussi grandes. Mesure
# sur 150 maisons de Mimizan sans diagnostic ni vente connus, recherchees
# sans DPE avec leur contenance exacte : la bonne parcelle sortait dans
# les dix premieres 27 % du temps a 10 %, 55 % a 1,5 %. La marge saisie a
# l'ecran, elle, prime toujours.
#
# Ce que la parcelle ne dit pas : un terrain fait de deux parcelles — la
# maison sur l'une, le jardin sur l'autre — y parait plus petit. Le
# classement n'eliminant personne, le bien reste dans la liste, plus bas.
TOLERANCE_TERRAIN_PCT = 10.0


def tolerance_terrain_par_defaut(terrain):
    """La marge, en %, que merite un terrain ecrit ainsi dans une annonce."""
    if terrain % 100 == 0:
        return TOLERANCE_TERRAIN_PCT           # 900 : arrondi a la centaine
    if terrain % 50 == 0:
        return 6.0                             # 1 250
    if terrain % 10 == 0:
        return 3.0                             # 910
    return 1.5                                 # 905 : la contenance, recopiee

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
        defaut = tolerance_terrain_par_defaut(attendu) if cle_tolerance == "terrain" else None
        tolerance = _nombre(tolerances.get(cle_tolerance, defaut))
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
                       # La marge du terrain effectivement appliquee.
                       "terrain": pourcentages.get("terrain")},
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


# =====================================================================
#  Sans DPE : chercher la PARCELLE
# =====================================================================
# Une annonce sans DPE — pas encore fait, ou tu — ne laisse que la surface
# habitable et le terrain. Les diagnostics ne servent alors plus a rien :
# le bien n'en a peut-etre aucun en base. On classe donc les PARCELLES de
# la commune, d'apres ce que le cadastre et les ventes en disent.
#
# Ce qu'ils en disent n'a pas la meme valeur, et c'est mesure (Mimizan,
# novembre 2026) :
#
#   - le TERRAIN du cadastre est exact : sur 451 ventes d'une seule
#     parcelle, le terrain vendu lui est egal a chaque fois. Il compte
#     DOUBLE dans le classement ;
#   - la SURFACE n'est connue exactement que si le bien a ete vendu : DVF
#     donne la surface batie vendue, a 8 % pres de celle du diagnostic pour
#     la moitie des ventes. Tolerance 15 % ;
#   - un DIAGNOSTIC present sur la parcelle — un seul logement — donne la
#     surface habitable elle-meme, meme si l'annonce ne le cite pas : un
#     DPE ancien, ou pas encore affiche. Tolerance 10 % ;
#   - sinon il ne reste que l'EMPRISE AU SOL des batiments du cadastre, qui
#     n'est pas une surface habitable : garages, auvents, murs y entrent,
#     un etage n'y entre pas. La surface habitable n'en fait en moyenne que
#     71 % — mais d'une maison a l'autre, l'ecart depasse 30 % une fois sur
#     deux. Tolerance 30 %, apres correction par ce rapport.
#
# Une maison sur cinq vendues a Mimizan s'etendait sur plusieurs
# parcelles. Quand la parcelle a ete vendue avec d'autres, son terrain est
# celui de la vente entiere : c'est lui que l'annonce donnera.

POIDS_SANS_DPE = {"terrain": 2.0, "surface": 1.0}
# D'ou vient la surface habitable d'une parcelle, de la plus sure a la
# moins sure, et la marge que merite chaque source.
SOURCES_SURFACE = ("vente", "diagnostic", "emprise")
TOLERANCES_SURFACE_PCT = {"vente": 15.0, "diagnostic": 10.0, "emprise": 30.0}
# Ce qu'une surface ESTIMEE ajoute a son ecart, quoi qu'il arrive : une
# estimation qui tombe pile n'est qu'une coincidence, et ne doit pas
# passer devant une surface mesuree presque aussi proche. Sans cela, le
# 18 rue des Ecoles — diagnostique, 122 m² pour 125 annonces — sortait
# derriere des parcelles de 905 m² dont l'emprise donnait 121 m².
#
# Mesure sur 150 maisons de Mimizan par categorie, terrain ecrit « 905 »
# puis « 900 » (bonne parcelle premiere / dans les dix premieres) :
#
#                         sans penalite         penalite 0,5
#   vendue                 78 % / 41 %*          92 % / 73 %*
#   un DPE en base         65 % / 38 %*          83 % / 70 %*
#   ni vente ni DPE        19 % / 55 %           13 % / 53 %
#                         (* dans les dix premieres, terrain « 900 »)
#
# Une maison mise en vente a un DPE, que l'ADEME publie vite : meme si
# l'annonce ne le donne pas, il est le plus souvent deja en base.
INCERTITUDE_SURFACE = {"vente": 0.0, "diagnostic": 0.0, "emprise": 0.5}
# Surface habitable / emprise au sol, quand la commune ne permet pas de la
# mesurer elle-meme (moins de MAISONS_POUR_MESURER maisons utilisables).
RAPPORT_HABITABLE_EMPRISE = 0.71
MAISONS_POUR_MESURER = 30


def _rapport_habitable(conn, code_insee):
    """
    (rapport, nombre de maisons) : la surface habitable rapportee a
    l'emprise au sol, mesuree sur les maisons de LA COMMUNE qui ont un
    diagnostic seul sur leur parcelle. Un bourg de maisons a etage n'a pas
    le rapport d'une station balneaire de plain-pied.
    """
    rapports = sorted(ligne[0] for ligne in conn.execute(
        "SELECT d.surface_habitable / p.emprise_batie_m2 FROM dpe d"
        " JOIN parcelle p ON p.id = d.parcelle_id AND p.retiree_le IS NULL"
        " WHERE p.code_insee = ? AND lower(d.type_batiment) = 'maison'"
        "   AND d.surface_habitable BETWEEN 40 AND 400 AND p.emprise_batie_m2 > 20"
        "   AND p.contenance_m2 < 3000"
        "   AND (SELECT count(DISTINCT d2.adresse) FROM dpe d2"
        "        WHERE d2.parcelle_id = p.id) = 1", (str(code_insee),)))
    if len(rapports) < MAISONS_POUR_MESURER:
        return RAPPORT_HABITABLE_EMPRISE, len(rapports)
    return rapports[len(rapports) // 2], len(rapports)


def _parcelles(code_insee):
    """Les parcelles de la commune, et ce que diagnostics et ventes en disent."""
    code_insee = str(code_insee)
    with connexion() as conn:
        parcelles = [dict(ligne) for ligne in conn.execute(
            "SELECT id AS parcelle_id, section, numero, contenance_m2, emprise_batie_m2,"
            "       nb_batiments, latitude, longitude"
            "  FROM parcelle WHERE code_insee = ? AND retiree_le IS NULL", (code_insee,))]

        # Les diagnostics de chaque parcelle : le plus recent donne l'adresse
        # et, si la parcelle n'en porte qu'UN logement — une seule adresse —,
        # la surface habitable. Plusieurs adresses, c'est plusieurs
        # logements : aucune surface n'est celle du bien.
        diagnostics = {}
        for ligne in conn.execute(
                "SELECT d.parcelle_carte, d.adresse, d.surface_habitable, d.type_batiment,"
                "       g.n, g.adresses,"
                "       row_number() OVER (PARTITION BY d.parcelle_carte"
                "                          ORDER BY d.date_etablissement DESC) AS rang"
                # Par la PARCELLE, et non par le code commune du diagnostic :
                # celui-ci manque parfois, et la parcelle, elle, ne ment pas.
                "  FROM dpe d JOIN (SELECT parcelle_carte, count(*) AS n,"
                "                          count(DISTINCT adresse) AS adresses"
                "                     FROM dpe WHERE parcelle_carte IN"
                "                          (SELECT id FROM parcelle WHERE code_insee = ?)"
                "                    GROUP BY parcelle_carte) g"
                "    ON g.parcelle_carte = d.parcelle_carte", (code_insee,)):
            if ligne["rang"] == 1:
                diagnostics[ligne["parcelle_carte"]] = dict(ligne)

        # La derniere vente d'une maison — seule, ou avec sa dependance —
        # sur chaque parcelle : sa surface batie, et le terrain vendu en tout.
        ventes = {}
        for ligne in conn.execute(
                "SELECT mp.parcelle_id, m.date_mutation, m.valeur_fonciere, m.surface_bati_m2,"
                "       m.surface_terrain_m2, m.nb_parcelles, m.adresse"
                "  FROM mutation m JOIN mutation_parcelle mp ON mp.mutation_id = m.id"
                " WHERE m.code_insee = ? AND m.types_locaux_json LIKE '%Maison%'"
                "   AND m.nb_locaux BETWEEN 1 AND 2"
                " ORDER BY m.date_mutation", (code_insee,)):
            ventes[ligne["parcelle_id"]] = dict(ligne)       # la plus recente l'emporte

        rapport, maisons = _rapport_habitable(conn, code_insee)

    for parcelle in parcelles:
        diagnostic = diagnostics.get(parcelle["parcelle_id"]) or {}
        vente = ventes.get(parcelle["parcelle_id"])
        parcelle["diagnostics"] = diagnostic.get("n", 0)
        parcelle["adresse"] = diagnostic.get("adresse") or (vente or {}).get("adresse")
        parcelle["vente"] = None if vente is None else {
            "date": vente["date_mutation"], "prix": vente["valeur_fonciere"],
            "surface": vente["surface_bati_m2"], "terrain": vente["surface_terrain_m2"],
            "parcelles": vente["nb_parcelles"]}

        # Le terrain du bien : celui de la vente entiere quand la parcelle a
        # ete vendue avec d'autres, sinon le sien.
        terrain = parcelle["contenance_m2"]
        if vente and (vente["nb_parcelles"] or 1) > 1 and vente["surface_terrain_m2"]:
            terrain, origine_terrain = vente["surface_terrain_m2"], "vente"
        else:
            origine_terrain = "cadastre"
        parcelle["terrain_m2"], parcelle["origine_terrain"] = terrain, origine_terrain

        # La surface habitable : de la source la plus sure qui la donne.
        un_logement = (diagnostic.get("adresses") == 1 and diagnostic.get("surface_habitable")
                       and str(diagnostic.get("type_batiment") or "").lower()
                       in ("maison", "logement", ""))
        connues = {
            "vente": vente["surface_bati_m2"] if vente else None,
            "diagnostic": diagnostic.get("surface_habitable") if un_logement else None,
            "emprise": (None if parcelle["emprise_batie_m2"] is None
                        else round((parcelle["emprise_batie_m2"] or 0) * rapport, 1)),
        }
        parcelle["surface_m2"], parcelle["origine_surface"] = next(
            ((connues[source], source) for source in SOURCES_SURFACE if connues[source]),
            (connues["emprise"], "emprise" if connues["emprise"] is not None else None))
    return parcelles, {"rapport": round(rapport, 3), "maisons": maisons}


def _tolerance_surface(parcelle, attendu):
    return attendu * TOLERANCES_SURFACE_PCT.get(parcelle["origine_surface"], 30.0) / 100


def identifier_sans_dpe(criteres, tolerances=None, filtres=None, combien=40):
    """
    Classe les PARCELLES de la commune par ressemblance avec une annonce
    qui ne donne que la surface habitable et le terrain.

    Meme principe que `identifier` : personne n'est elimine, l'entonnoir
    montre ce que chaque critere retient, et le classement suit l'ecart
    moyen — ici pondere, le terrain comptant double.
    """
    if not isinstance(criteres, dict):
        raise ValueError("Les critères doivent former un ensemble clé/valeur.")
    if tolerances is not None and not isinstance(tolerances, dict):
        raise ValueError("Les tolérances doivent former un ensemble clé/valeur.")
    if filtres is not None and not isinstance(filtres, dict):
        raise ValueError("Les filtres doivent former un ensemble clé/valeur.")
    code_insee = str((filtres or {}).get("code_insee") or "").strip()
    if not code_insee:
        raise ValueError("Sans DPE, la recherche porte sur les parcelles d'UNE commune : "
                         "choisissez-la d'abord.")

    # --- Les deux criteres, et eux seuls --------------------------------
    attendus = {}
    for cle, libelle in (("terrain", "Terrain"), ("surface", "Surface habitable")):
        brut = criteres.get(cle)
        if brut is None or str(brut).strip() == "":
            continue
        valeur = _nombre(brut)
        if valeur is None or isinstance(brut, bool):
            raise ValueError(f"{libelle} : un nombre est attendu, pas « {brut} ».")
        if valeur <= 0:
            raise ValueError(f"{libelle} : une surface supérieure à zéro est attendue.")
        attendus[cle] = valeur
    saisie = (tolerances or {}).get("terrain")
    if saisie in (None, ""):
        pct_terrain = tolerance_terrain_par_defaut(attendus.get("terrain", 100))
    else:
        pct_terrain = _nombre(saisie)
    if pct_terrain is None or pct_terrain <= 0 or isinstance(saisie, bool):
        raise ValueError("La tolérance sur le terrain doit être un nombre supérieur à zéro.")

    parcelles, mesure = _parcelles(code_insee)

    def ecart(parcelle, cle):
        valeur = parcelle["terrain_m2" if cle == "terrain" else "surface_m2"]
        if valeur is None:
            return None
        if cle == "terrain":
            return abs(valeur - attendus[cle]) / (attendus[cle] * pct_terrain / 100)
        return abs(valeur - attendus[cle]) / _tolerance_surface(parcelle, attendus[cle])

    # --- Entonnoir : le terrain d'abord, c'est lui qui prime -------------
    entonnoir, cumules = [], list(parcelles)
    for cle in ("terrain", "surface"):
        if cle not in attendus:
            continue
        seuls = [p for p in parcelles if (e := ecart(p, cle)) is not None and e <= 1]
        cumules = [p for p in cumules if (e := ecart(p, cle)) is not None and e <= 1]
        entonnoir.append({
            "critere": cle,
            "libelle": "terrain" if cle == "terrain" else "surface habitable",
            "attendu": attendus[cle], "unite": "m²",
            "tolerance": attendus[cle] * pct_terrain / 100 if cle == "terrain" else None,
            "tolerance_pct": pct_terrain if cle == "terrain" else None,
            "tolerance_texte": (None if cle == "terrain" else
                                f"{TOLERANCES_SURFACE_PCT['vente']:g} % si vendue, "
                                f"{TOLERANCES_SURFACE_PCT['diagnostic']:g} % si diagnostiquée, "
                                f"{TOLERANCES_SURFACE_PCT['emprise']:g} % si estimée"),
            "seuls": len(seuls), "cumules": len(cumules),
            "renseignes": sum(1 for p in parcelles
                              if p["terrain_m2" if cle == "terrain" else "surface_m2"] is not None),
            "poids": POIDS_SANS_DPE[cle],
        })

    # --- Classement, pondere, sans elimination ---------------------------
    notes = []
    if attendus:
        poids_total = sum(POIDS_SANS_DPE[cle] for cle in attendus)
        for parcelle in parcelles:
            ecarts, total, incertitude = {}, 0.0, 0.0
            for cle in attendus:
                e = ecart(parcelle, cle)
                ecarts[cle] = None if e is None else round(e, 3)
                if cle == "surface" and e is not None:
                    incertitude = INCERTITUDE_SURFACE.get(parcelle["origine_surface"], 0.0)
                total += POIDS_SANS_DPE[cle] * ((ECART_SI_ABSENT if e is None else e)
                                                + (incertitude if cle == "surface" else 0.0))
            # Les ecarts par critere restent BRUTS, ce qu'on lit a l'ecran ;
            # l'incertitude d'une surface estimee n'entre que dans la moyenne.
            notes.append(dict(parcelle, ecarts=ecarts, incertitude_surface=incertitude,
                              ecart_moyen=round(total / poids_total, 3)))
        # A ecart egal, une parcelle batie passe devant un terrain nu : c'est
        # une maison qu'on cherche.
        notes.sort(key=lambda p: (p["ecart_moyen"], not (p["emprise_batie_m2"] or 0) > 0,
                                  p["parcelle_id"]))

    if not parcelles:
        diagnostic = ("Le cadastre de cette commune n'est pas chargé. Choisissez-la de "
                      "nouveau depuis l'accueil : il sera téléchargé.")
    elif not attendus:
        diagnostic = "Saisissez le terrain ou la surface habitable de l'annonce."
    elif entonnoir and entonnoir[-1]["cumules"] == 0:
        diagnostic = ("Aucune parcelle ne colle aux deux chiffres à la fois. Le terrain "
                      "peut s'étendre sur plusieurs parcelles jamais vendues ensemble, ou "
                      "l'annonce arrondir largement ; le classement ci-dessous reste valable : "
                      "rien n'a été éliminé.")
    else:
        diagnostic = None

    return {
        "mode": "parcelles",
        "criteres": attendus,
        "tolerances": {"terrain": pct_terrain},
        "entonnoir": entonnoir,
        "examines": len(parcelles),
        "classes": len(notes),
        "resultats": notes[:combien],
        "diagnostic": diagnostic,
        "mesure": mesure,
    }
