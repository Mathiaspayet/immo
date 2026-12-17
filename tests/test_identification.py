# -*- coding: utf-8 -*-
"""
F2 — identification d'un bien depuis les chiffres d'une annonce.

L'exigence centrale du CDC : ne jamais eliminer sans expliquer.
"""

import pytest

from app.metier import identification
from tests.conftest import inserer_dpe

TOLERANCES = {"surface": 3.0, "conso": 5.0, "ges": 1.5}


@pytest.fixture()
def quartier(base):
    """Un petit lot de logements, dont un qui correspond a l'annonce."""
    inserer_dpe(n_dpe="CIBLE", adresse="19 Avenue des Oiseaux",
                surface_habitable=149.0, conso_ep_m2=215.2, conso_ef_m2=158.0,
                ges_m2=7.0, etiquette_dpe="D", etiquette_ges="B")
    inserer_dpe(n_dpe="PROCHE", adresse="40 Avenue du Parc",
                surface_habitable=147.1, conso_ep_m2=211.8, conso_ef_m2=145.0,
                ges_m2=7.0, etiquette_dpe="D", etiquette_ges="B")
    inserer_dpe(n_dpe="LOIN", adresse="3 Rue Lointaine",
                surface_habitable=62.0, conso_ep_m2=90.0, conso_ef_m2=70.0,
                ges_m2=2.0, etiquette_dpe="B", etiquette_ges="A")
    inserer_dpe(n_dpe="SANS_CHIFFRES", adresse="9 Rue Muette",
                surface_habitable=None, conso_ep_m2=None, conso_ef_m2=None,
                ges_m2=None, etiquette_dpe="D", etiquette_ges="B")


ANNONCE = {"surface": 144.0, "conso_ep": 216.0, "conso_ef": 158.0, "ges": 7.0}


def test_rien_n_est_elimine(quartier):
    """
    Le bien recherche fait 149 m2 alors que l'annonce en annonce 144 : un
    filtre strict a +/- 3 m2 le ferait disparaitre. Il doit rester classe.
    """
    resultat = identification.identifier(ANNONCE, tolerances=TOLERANCES)
    numeros = [ligne["n_dpe"] for ligne in resultat["resultats"]]
    assert "CIBLE" in numeros
    # Seul le logement sans aucun chiffre comparable sort du classement.
    assert resultat["classes"] == 3
    assert resultat["examines"] == 4


def test_le_meilleur_candidat_arrive_en_tete(quartier):
    resultat = identification.identifier(ANNONCE, tolerances=TOLERANCES)
    assert resultat["resultats"][0]["n_dpe"] == "CIBLE"


def test_entonnoir_critere_par_critere(quartier):
    resultat = identification.identifier(ANNONCE, tolerances=TOLERANCES)
    par_critere = {etape["critere"]: etape for etape in resultat["entonnoir"]}

    # 144 +/- 3 m2 : ni 149 ni 147,1 n'entrent.
    assert par_critere["surface"]["seuls"] == 0
    # 216 +/- 5 kWh : 215,2 et 211,8 entrent tous les deux.
    assert par_critere["conso_ep"]["seuls"] == 2
    # Le cumul ne peut que decroitre.
    cumules = [etape["cumules"] for etape in resultat["entonnoir"]]
    assert cumules == sorted(cumules, reverse=True)


def test_l_entonnoir_signale_les_criteres_peu_renseignes(quartier):
    resultat = identification.identifier(ANNONCE, tolerances=TOLERANCES)
    par_critere = {etape["critere"]: etape for etape in resultat["entonnoir"]}
    # Trois logements sur quatre portent une surface.
    assert par_critere["surface"]["renseignes"] == 3


def test_diagnostic_designe_le_chiffre_a_suspecter(quartier):
    """
    Quand l'entonnoir se ferme, le message doit nommer le critere sur lequel
    le mieux classe s'ecarte — pas seulement l'etape ou le cumul s'annule.
    """
    resultat = identification.identifier(ANNONCE, tolerances=TOLERANCES)
    assert resultat["diagnostic"]
    assert "surface habitable" in resultat["diagnostic"]
    assert "19 Avenue des Oiseaux" in resultat["diagnostic"]
    assert "rien n'a été éliminé" in resultat["diagnostic"].lower()


def test_une_tolerance_plus_large_rouvre_l_entonnoir(quartier):
    resultat = identification.identifier(
        ANNONCE, tolerances={**TOLERANCES, "surface": 10.0})
    par_critere = {etape["critere"]: etape for etape in resultat["entonnoir"]}
    assert par_critere["surface"]["seuls"] == 2
    assert resultat["diagnostic"] is None       # l'entonnoir ne se ferme plus


def test_valeur_absente_n_est_pas_un_ecart(quartier):
    """Un critere non renseigne vaut None, jamais zero : ce n'est pas un
    logement qui colle parfaitement."""
    resultat = identification.identifier({"surface": 149.0}, tolerances=TOLERANCES)
    par_numero = {l["n_dpe"]: l for l in resultat["resultats"]}
    assert "SANS_CHIFFRES" not in par_numero
    assert par_numero["CIBLE"]["ecarts"]["surface"] == 0.0


def test_classement_sur_les_seules_etiquettes(quartier):
    """Sans aucun chiffre, on classe sur la concordance des classes."""
    resultat = identification.identifier(
        {"etiquette_dpe": "D", "etiquette_ges": "B"}, tolerances=TOLERANCES)
    assert resultat["resultats"][0]["etiquettes_concordantes"] == 2


def test_message_quand_le_cache_est_vide(base):
    resultat = identification.identifier(ANNONCE, tolerances=TOLERANCES)
    assert "cache est vide" in resultat["diagnostic"]


def test_message_quand_aucun_critere_n_est_saisi(quartier):
    resultat = identification.identifier({}, tolerances=TOLERANCES)
    assert "Saisissez au moins un chiffre" in resultat["diagnostic"]


def test_les_deux_chiffres_du_dpe_suffisent(quartier):
    """
    Le cas courant : une annonce ne donne que l'energie primaire et le GES.

    Rien d'autre n'est exige, et le bon candidat sort quand meme en tete.
    Mesure sur Mimizan : l'energie primaire seule ramene 4 343 logements a
    65, le GES avec elle a 45.
    """
    resultat = identification.identifier({"conso_ep": 216.0, "ges": 7.0},
                                         tolerances=TOLERANCES)
    assert resultat["resultats"][0]["n_dpe"] == "CIBLE"
    # L'entonnoir ne compte que ce qui a ete renseigne.
    assert [e["critere"] for e in resultat["entonnoir"]] == ["conso_ep", "ges"]


def test_un_seul_chiffre_suffit_aussi(quartier):
    """Chaque critere est facultatif SEPAREMENT, pas seulement en bloc."""
    for critere, valeur in [("conso_ep", 216.0), ("ges", 7.0),
                            ("surface", 144.0), ("conso_ef", 158.0)]:
        resultat = identification.identifier({critere: valeur},
                                             tolerances=TOLERANCES)
        assert resultat["resultats"], f"{critere} seul ne renvoie rien"
        assert [e["critere"] for e in resultat["entonnoir"]] == [critere]


def test_chaque_chiffre_ajoute_resserre_l_entonnoir(quartier):
    """Ce que le formulaire promet : ajouter un chiffre restreint, jamais
    l'inverse."""
    cumuls = []
    criteres = {}
    for cle, valeur in [("conso_ep", 216.0), ("ges", 7.0), ("surface", 144.0)]:
        criteres[cle] = valeur
        resultat = identification.identifier(dict(criteres), tolerances=TOLERANCES)
        cumuls.append(resultat["entonnoir"][-1]["cumules"])
    assert cumuls == sorted(cumuls, reverse=True), cumuls


def test_le_type_n_ecarte_pas_un_dpe_d_avant_2021(base):
    """La base d'avant juillet 2021 ecrit « Logement » : choisir « maison »
    ne doit pas faire disparaitre le DPE de 2019 que cite l'annonce."""
    from app.metier import identification

    inserer_dpe(n_dpe="ANCIEN", type_batiment="Logement", jeu_de_donnees="ancien",
                surface_habitable=120.0, code_insee="40184")
    inserer_dpe(n_dpe="APPART", type_batiment="appartement", surface_habitable=120.0,
                code_insee="40184")
    trouves = {c["n_dpe"] for c in identification._candidats(
        {"code_insee": "40184", "type_batiment": "maison"})}
    assert trouves == {"ANCIEN"}


# ---------------------------------------------------------------------
#  Un critere que la base ne renseigne pas
# ---------------------------------------------------------------------

def test_un_diagnostic_vierge_ne_passe_pas_devant_le_bon_candidat(base):
    """
    Mesure sur Mimizan, annonce du 18 rue des Ecoles : 125 m², 511 kWh,
    19 kg. Un diagnostic de 2015, vierge de toute consommation mais de
    125 m² tout rond, sortait PREMIER avec un ecart de zero — devant le
    seul logement qui collait aux trois chiffres.
    """
    inserer_dpe(n_dpe="LE_BON", adresse="18 Rue des Ecoles", surface_habitable=122.2,
                conso_ep_m2=511.0, ges_m2=19.0)
    inserer_dpe(n_dpe="VIERGE", adresse="15 Avenue de la Gare", surface_habitable=125.0,
                conso_ep_m2=None, conso_ef_m2=None, ges_m2=None)
    inserer_dpe(n_dpe="AILLEURS", adresse="3 Rue Lointaine", surface_habitable=125.0,
                conso_ep_m2=180.0, ges_m2=40.0)

    resultat = identification.identifier({"surface": 125, "conso_ep": 511, "ges": 19},
                                         tolerances=TOLERANCES)

    ordre = [ligne["n_dpe"] for ligne in resultat["resultats"]]
    assert ordre == ["LE_BON", "VIERGE", "AILLEURS"]
    par_numero = {ligne["n_dpe"]: ligne for ligne in resultat["resultats"]}
    # Un critere absent vaut une tolerance : (0 + 1 + 1) / 3.
    assert par_numero["VIERGE"]["ecart_moyen"] == pytest.approx(0.667, abs=0.001)
    assert par_numero["VIERGE"]["ecarts"]["conso_ep"] is None      # et reste dit absent
    assert par_numero["LE_BON"]["ecart_moyen"] < 0.5


def test_un_critere_absent_ne_change_rien_quand_tout_est_renseigne(quartier):
    resultat = identification.identifier(ANNONCE, tolerances=TOLERANCES)
    cible = resultat["resultats"][0]
    attendu = sum(cible["ecarts"][cle] for cle in ("surface", "conso_ep", "conso_ef", "ges")) / 4
    assert cible["ecart_moyen"] == pytest.approx(attendu, abs=0.001)


# ---------------------------------------------------------------------
#  Les saisies qui n'en sont pas
# ---------------------------------------------------------------------

def test_un_chiffre_illisible_est_refuse_et_nomme(quartier):
    """« 1O » pour 10 : le critere disparaissait sans rien dire."""
    with pytest.raises(ValueError, match="(?i)émissions GES.*1O"):
        identification.identifier({"conso_ep": 216, "ges": "1O"}, tolerances=TOLERANCES)


def test_un_champ_vide_reste_ignore(quartier):
    resultat = identification.identifier({"conso_ep": 216, "ges": "", "surface": None},
                                         tolerances=TOLERANCES)
    assert [e["critere"] for e in resultat["entonnoir"]] == ["conso_ep"]
    assert resultat["criteres"] == {"conso_ep": 216.0}


def test_la_virgule_decimale_est_comprise(quartier):
    resultat = identification.identifier({"conso_ep": "215,2"}, tolerances=TOLERANCES)
    assert resultat["resultats"][0]["n_dpe"] == "CIBLE"


@pytest.mark.parametrize("tolerance", [0, -3, "abc"])
def test_une_tolerance_nulle_ou_negative_est_refusee(quartier, tolerance):
    """Negative, elle rendait tous les ecarts negatifs — et tout le monde conforme."""
    with pytest.raises(ValueError, match="tolérance sur la surface"):
        identification.identifier({"surface": 144}, tolerances={"surface": tolerance})


def test_une_tolerance_laissee_vide_reprend_celle_des_reglages(quartier):
    resultat = identification.identifier({"surface": 144}, tolerances={"surface": None, "conso": ""})
    assert resultat["tolerances"]["surface"] == 3.0


@pytest.mark.parametrize("corps", [
    {"criteres": "x"}, {"criteres": {"surface": 100}, "tolerances": "x"},
    {"criteres": {"surface": 100}, "filtres": [1]}, {"criteres": {"surface": float("inf")}},
    {"criteres": {"surface": 100}, "combien": -1}, {"criteres": {"surface": 100}, "combien": "dix"},
    {"criteres": {"surface": True}},
])
def test_une_demande_mal_formee_repond_400_pas_500(quartier, corps):
    import json

    from fastapi.testclient import TestClient

    from app.main import application
    with TestClient(application) as client:
        reponse = client.post("/api/identification", content=json.dumps(corps),
                              headers={"Content-Type": "application/json"})
    assert reponse.status_code == 400, reponse.text
    assert reponse.json()["detail"]


# ---------------------------------------------------------------------
#  Le terrain : la parcelle du diagnostic
# ---------------------------------------------------------------------

def _parcelle(identifiant, contenance, retiree=False):
    from app.base.connexion import transaction
    with transaction() as conn:
        conn.execute(
            "INSERT INTO parcelle (id, code_insee, section, numero, contenance_m2, importe_le,"
            " retiree_le) VALUES (?, '40184', 'AB', ?, ?, '2026-11-01T07:00:00', ?)",
            (identifiant, identifiant[-4:], contenance, "2026-11-02" if retiree else None))


@pytest.fixture()
def rue_des_ecoles(base):
    """Trois maisons de meme surface ; seule la bonne a le bon terrain."""
    _parcelle("40184000AB0195", 905.0)
    _parcelle("40184000AB0200", 450.0)
    _parcelle("40184000AB0300", 2400.0)
    inserer_dpe(n_dpe="LE_BON", adresse="18 Rue des Ecoles", surface_habitable=122.2,
                parcelle_id="40184000AB0195")
    inserer_dpe(n_dpe="PETIT", adresse="3 Rue des Pins", surface_habitable=124.0,
                parcelle_id="40184000AB0200")
    inserer_dpe(n_dpe="GRAND", adresse="9 Allée des Chênes", surface_habitable=125.0,
                parcelle_id="40184000AB0300")
    inserer_dpe(n_dpe="SANS_PARCELLE", adresse="Rue des Ecoles", surface_habitable=125.0)


def test_le_terrain_departage_des_maisons_de_meme_surface(rue_des_ecoles):
    """Mesure sur Mimizan : 125 m² seuls ramenent 68 logements, avec un
    terrain de 900 m² il en reste 10."""
    seule = identification.identifier({"surface": 125}, tolerances=TOLERANCES)
    avec = identification.identifier({"surface": 125, "terrain": 900}, tolerances=TOLERANCES)

    assert seule["entonnoir"][-1]["cumules"] == 4
    assert avec["entonnoir"][-1]["cumules"] == 1
    assert avec["resultats"][0]["n_dpe"] == "LE_BON"
    assert avec["resultats"][0]["terrain_m2"] == 905.0


def test_la_tolerance_du_terrain_est_un_pourcentage(rue_des_ecoles):
    """900 annonces pour 905 : a l'interieur. 10 % de 900, c'est 90 m²."""
    resultat = identification.identifier({"terrain": 900}, tolerances=TOLERANCES)
    etape = resultat["entonnoir"][0]
    assert etape["tolerance_pct"] == 10.0 and etape["tolerance"] == pytest.approx(90.0)
    assert resultat["tolerances"]["terrain"] == 10.0
    par_numero = {l["n_dpe"]: l for l in resultat["resultats"]}
    assert par_numero["LE_BON"]["ecarts"]["terrain"] == pytest.approx(5 / 90, abs=0.001)

    # « 1 050 m² » pour 905 : hors des 10 % (945 au moins), dedans a 15 %.
    assert identification.identifier({"terrain": 1050})["entonnoir"][0]["cumules"] == 0
    assert identification.identifier(
        {"terrain": 1050}, tolerances={"terrain": 15})["entonnoir"][0]["cumules"] == 1


def test_un_diagnostic_sans_parcelle_reste_classe(rue_des_ecoles):
    """Le terrain absent compte pour une tolerance, comme tout critere."""
    resultat = identification.identifier({"surface": 125, "terrain": 900}, tolerances=TOLERANCES)
    par_numero = {l["n_dpe"]: l for l in resultat["resultats"]}
    assert "SANS_PARCELLE" in par_numero
    assert par_numero["SANS_PARCELLE"]["ecarts"]["terrain"] is None
    assert resultat["entonnoir"][-1]["renseignes"] == 3


def test_une_parcelle_retiree_ne_donne_plus_de_terrain(base):
    _parcelle("40184000AB0180", 1090.0, retiree=True)
    inserer_dpe(n_dpe="X", surface_habitable=160.0, parcelle_id="40184000AB0180")
    resultat = identification.identifier({"terrain": 1090})
    assert resultat["resultats"] == [] or resultat["resultats"][0]["terrain_m2"] is None


@pytest.mark.parametrize("criteres, tolerances, extrait", [
    ({"terrain": 0}, None, "supérieure à zéro"),
    ({"terrain": "neuf cents"}, None, "Terrain : un nombre"),
    ({"terrain": 900}, {"terrain": 0}, "tolérance sur le terrain"),
])
def test_un_terrain_mal_saisi_est_refuse(rue_des_ecoles, criteres, tolerances, extrait):
    with pytest.raises(ValueError, match=extrait):
        identification.identifier(criteres, tolerances=tolerances)


def test_les_filtres_restent_justes_avec_la_jointure(base):
    """La jointure au cadastre rend des noms de colonnes ambigus — code
    INSEE, position : chaque filtre doit viser le diagnostic."""
    _parcelle("40184000AB0195", 905.0)
    inserer_dpe(n_dpe="ICI", code_insee="40184", parcelle_id="40184000AB0195")
    inserer_dpe(n_dpe="AILLEURS", code_insee="31282")
    resultat = identification.identifier({"surface": 120}, filtres={"code_insee": "40184"})
    assert [l["n_dpe"] for l in resultat["resultats"]] == ["ICI"]


# =====================================================================
#  Sans DPE : classer les parcelles
# =====================================================================

def _parcelle_batie(identifiant, contenance, emprise, code_insee="40184"):
    from app.base.connexion import transaction
    with transaction() as conn:
        conn.execute(
            "INSERT INTO parcelle (id, code_insee, section, numero, contenance_m2, emprise_batie_m2,"
            " nb_batiments, latitude, longitude, importe_le)"
            " VALUES (?, ?, 'AB', ?, ?, ?, ?, 44.21, -1.29, '2026-11-01T07:00:00')",
            (identifiant, code_insee, identifiant[-4:], contenance, emprise, 1 if emprise else 0))


def _vente(identifiant, parcelles, surface, terrain, date="2024-06-01", prix=300000.0):
    from app.base.connexion import transaction
    with transaction() as conn:
        conn.execute(
            "INSERT INTO mutation (id, code_insee, date_mutation, nature, valeur_fonciere,"
            " nb_parcelles, nb_locaux, surface_bati_m2, surface_terrain_m2, types_locaux_json,"
            " importe_le, adresse) VALUES (?, '40184', ?, 'Vente', ?, ?, 1, ?, ?, ?,"
            " '2026-11-01T07:00:00', '9 RUE DES TESTS')",
            (identifiant, date, prix, len(parcelles), surface, terrain, '["Maison"]'))
        for parcelle in parcelles:
            conn.execute("INSERT INTO mutation_parcelle (mutation_id, parcelle_id) VALUES (?, ?)",
                         (identifiant, parcelle))


ICI = {"code_insee": "40184"}


def _rangs(resultat):
    return [ligne["parcelle_id"] for ligne in resultat["resultats"]]


def test_sans_dpe_la_recherche_porte_sur_les_parcelles(base):
    """Le bien n'a aucun diagnostic en base : en mode normal, il est introuvable."""
    _parcelle_batie("40184000AB0195", 905.0, 130.0)
    _parcelle_batie("40184000AB0300", 2400.0, 160.0)

    resultat = identification.identifier_sans_dpe({"terrain": 905, "surface": 92}, filtres=ICI)

    assert resultat["mode"] == "parcelles"
    assert _rangs(resultat)[0] == "40184000AB0195"
    assert resultat["examines"] == 2
    assert identification.identifier({"surface": 92}, filtres=ICI)["resultats"] == []


def test_sans_dpe_le_terrain_compte_double(base):
    """
    Deux parcelles, chacune a UNE tolerance de l'annonce : l'une sur le
    terrain, l'autre sur la surface. Le terrain, exact au cadastre, l'emporte.
    """
    # Annonce : 905 m² (marge 1,5 % = 13,6 m²), 100 m² (emprise : marge 30 m²).
    rapport = identification.RAPPORT_HABITABLE_EMPRISE
    _parcelle_batie("40184000AB0001", 905.0 + 13.575, 100 / rapport)        # terrain a 1 tolerance
    _parcelle_batie("40184000AB0002", 905.0, (100 + 30) / rapport)          # surface a 1 tolerance

    resultat = identification.identifier_sans_dpe({"terrain": 905, "surface": 100}, filtres=ICI)

    assert _rangs(resultat) == ["40184000AB0002", "40184000AB0001"]
    par_id = {l["parcelle_id"]: l for l in resultat["resultats"]}
    # Deux surfaces estimees, chacune avec sa demi-tolerance d'incertitude :
    # (2 × 0 + 1 × (1 + 0,5)) / 3 contre (2 × 1 + 1 × (0 + 0,5)) / 3
    assert par_id["40184000AB0002"]["ecart_moyen"] == pytest.approx(1.5 / 3, abs=0.01)
    assert par_id["40184000AB0001"]["ecart_moyen"] == pytest.approx(2.5 / 3, abs=0.01)


@pytest.mark.parametrize("terrain, attendu", [
    (900, 10.0), (2000, 10.0), (1250, 6.0), (910, 3.0), (905, 1.5), (1087, 1.5)])
def test_la_marge_du_terrain_suit_son_ecriture(terrain, attendu):
    """« 900 », c'est un arrondi ; « 905 », la contenance recopiee."""
    assert identification.tolerance_terrain_par_defaut(terrain) == attendu


def test_la_marge_saisie_prime_sur_l_ecriture(base):
    _parcelle_batie("40184000AB0195", 905.0, 130.0)
    # « 960 » : marge de 3 %, soit 931 a 989 — 905 n'y est pas ; a 10 %, si.
    auto = identification.identifier_sans_dpe({"terrain": 960}, filtres=ICI)
    large = identification.identifier_sans_dpe({"terrain": 960}, tolerances={"terrain": 10},
                                               filtres=ICI)
    assert auto["tolerances"]["terrain"] == 3.0 and auto["entonnoir"][0]["cumules"] == 0
    assert large["tolerances"]["terrain"] == 10.0 and large["entonnoir"][0]["cumules"] == 1


def test_la_surface_vient_de_la_source_la_plus_sure(base):
    """Vente, puis diagnostic d'un seul logement, puis emprise au sol."""
    _parcelle_batie("40184000AB0001", 600.0, 200.0)
    _vente("V1", ["40184000AB0001"], surface=118.0, terrain=600.0)
    _parcelle_batie("40184000AB0002", 600.0, 200.0)
    inserer_dpe(n_dpe="D1", parcelle_id="40184000AB0002", surface_habitable=104.0,
                adresse="2 rue du Diagnostic")
    _parcelle_batie("40184000AB0003", 600.0, 200.0)
    # Deux logements sur la parcelle : aucune surface n'est celle du bien.
    inserer_dpe(n_dpe="D2", parcelle_id="40184000AB0003", surface_habitable=60.0, adresse="3 rue A")
    inserer_dpe(n_dpe="D3", parcelle_id="40184000AB0003", surface_habitable=65.0, adresse="3 rue B")

    resultat = identification.identifier_sans_dpe({"surface": 110}, filtres=ICI)
    par_id = {l["parcelle_id"]: l for l in resultat["resultats"]}

    assert (par_id["40184000AB0001"]["surface_m2"], par_id["40184000AB0001"]["origine_surface"]) \
        == (118.0, "vente")
    assert (par_id["40184000AB0002"]["surface_m2"], par_id["40184000AB0002"]["origine_surface"]) \
        == (104.0, "diagnostic")
    assert par_id["40184000AB0003"]["origine_surface"] == "emprise"
    assert par_id["40184000AB0003"]["surface_m2"] == pytest.approx(
        200 * identification.RAPPORT_HABITABLE_EMPRISE, abs=0.1)
    assert par_id["40184000AB0002"]["adresse"] == "2 rue du Diagnostic"


def test_le_terrain_d_une_maison_vendue_en_plusieurs_parcelles(base):
    """Une maison sur cinq, a Mimizan : l'annonce donne le terrain entier."""
    _parcelle_batie("40184000AB0010", 600.0, 140.0)       # la maison
    _parcelle_batie("40184000AB0011", 450.0, 0.0)         # le jardin d'a cote
    _vente("V2", ["40184000AB0010", "40184000AB0011"], surface=120.0, terrain=1050.0)
    _parcelle_batie("40184000AB0020", 1050.0, 140.0)      # une autre maison, d'un seul tenant

    resultat = identification.identifier_sans_dpe({"terrain": 1050, "surface": 120}, filtres=ICI)
    par_id = {l["parcelle_id"]: l for l in resultat["resultats"]}

    assert par_id["40184000AB0010"]["terrain_m2"] == 1050.0
    assert par_id["40184000AB0010"]["origine_terrain"] == "vente"
    assert _rangs(resultat)[0] == "40184000AB0010"


def test_a_ecart_egal_une_parcelle_batie_passe_devant_un_terrain_nu(base):
    _parcelle_batie("40184000AB0001", 905.0, 0.0)
    _parcelle_batie("40184000AB0002", 905.0, 120.0)
    resultat = identification.identifier_sans_dpe({"terrain": 905}, filtres=ICI)
    assert _rangs(resultat) == ["40184000AB0002", "40184000AB0001"]


def test_le_rapport_habitable_se_mesure_sur_la_commune(base):
    """Sous 30 maisons utilisables, on garde le repere de Mimizan."""
    from app.base.connexion import connexion
    for numero in range(identification.MAISONS_POUR_MESURER):
        identifiant = f"40184000AC{numero:04d}"
        _parcelle_batie(identifiant, 600.0, 100.0)
        inserer_dpe(n_dpe=f"M{numero}", parcelle_id=identifiant, surface_habitable=90.0,
                    adresse=f"{numero} rue des Mesures")
        if numero == identification.MAISONS_POUR_MESURER - 2:
            with connexion() as conn:
                assert identification._rapport_habitable(conn, "40184") == (
                    identification.RAPPORT_HABITABLE_EMPRISE, numero + 1)
    with connexion() as conn:
        assert identification._rapport_habitable(conn, "40184") == (
            0.9, identification.MAISONS_POUR_MESURER)


def test_sans_dpe_les_chiffres_du_dpe_sont_ignores(base):
    _parcelle_batie("40184000AB0195", 905.0, 130.0)
    resultat = identification.identifier_sans_dpe(
        {"terrain": 905, "conso_ep": 511, "ges": 19, "etiquette_dpe": "G"}, filtres=ICI)
    assert resultat["criteres"] == {"terrain": 905.0}
    assert [e["critere"] for e in resultat["entonnoir"]] == ["terrain"]


@pytest.mark.parametrize("criteres, tolerances, filtres, extrait", [
    ({"terrain": 905}, None, {}, "choisissez-la"),
    ({"terrain": "neuf cents"}, None, ICI, "Terrain : un nombre"),
    ({"surface": -5}, None, ICI, "supérieure à zéro"),
    ({"terrain": 905}, {"terrain": 0}, ICI, "tolérance sur le terrain"),
])
def test_sans_dpe_les_saisies_fautives_sont_refusees(base, criteres, tolerances, filtres, extrait):
    with pytest.raises(ValueError, match=extrait):
        identification.identifier_sans_dpe(criteres, tolerances=tolerances, filtres=filtres)


def test_sans_dpe_les_messages(base):
    vide = identification.identifier_sans_dpe({"terrain": 905}, filtres=ICI)
    assert "cadastre de cette commune n'est pas chargé" in vide["diagnostic"]
    _parcelle_batie("40184000AB0195", 905.0, 130.0)
    rien = identification.identifier_sans_dpe({}, filtres=ICI)
    assert "Saisissez le terrain" in rien["diagnostic"] and rien["resultats"] == []
    ferme = identification.identifier_sans_dpe({"terrain": 3000, "surface": 400}, filtres=ICI)
    assert "Aucune parcelle ne colle" in ferme["diagnostic"]
    assert _rangs(ferme) == ["40184000AB0195"]                     # rien n'est elimine


def test_l_api_bascule_sur_les_parcelles(base):
    import json

    from fastapi.testclient import TestClient

    from app.main import application
    _parcelle_batie("40184000AB0195", 905.0, 130.0)
    with TestClient(application) as client:
        reponse = client.post("/api/identification", json={
            "criteres": {"terrain": 905}, "filtres": ICI, "sans_dpe": True})
        assert reponse.status_code == 200 and reponse.json()["mode"] == "parcelles"
        assert reponse.json()["resultats"][0]["parcelle_id"] == "40184000AB0195"
        refus = client.post("/api/identification", content=json.dumps(
            {"criteres": {"terrain": 905}, "filtres": ICI, "sans_dpe": "oui"}),
            headers={"Content-Type": "application/json"})
        assert refus.status_code == 400


def test_une_surface_estimee_ne_passe_pas_devant_une_surface_mesuree(base):
    """
    Le 18 rue des Ecoles : diagnostique, 122,2 m² pour 125 annonces. Il
    sortait derriere des parcelles de meme terrain dont l'emprise, par
    hasard, donnait 121 m² — une coincidence, pas une mesure.
    """
    rapport = identification.RAPPORT_HABITABLE_EMPRISE
    _parcelle_batie("40184000AB0195", 905.0, 130.0)
    inserer_dpe(n_dpe="LE_BON", parcelle_id="40184000AB0195", surface_habitable=122.2,
                adresse="18 Rue des Ecoles")
    _parcelle_batie("40184000AI0054", 905.0, 121 / rapport)

    resultat = identification.identifier_sans_dpe({"terrain": 905, "surface": 125}, filtres=ICI)

    assert _rangs(resultat) == ["40184000AB0195", "40184000AI0054"]
    estimee = resultat["resultats"][1]
    # Ecart brut 4/37,5 = 0,11, plus 0,5 d'incertitude, pondere 1 sur 3.
    assert estimee["ecart_moyen"] == pytest.approx((0.107 + 0.5) / 3, abs=0.01)
    # L'ecart affiche par critere reste l'ecart brut.
    assert estimee["ecarts"]["surface"] == pytest.approx(0.107, abs=0.01)
    assert estimee["incertitude_surface"] == 0.5
    assert resultat["resultats"][0]["incertitude_surface"] == 0.0
