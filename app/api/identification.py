# -*- coding: utf-8 -*-
"""
api/identification.py — F2 : identifier un bien depuis les chiffres d'une annonce.
"""

import logging

from fastapi import APIRouter, Body, HTTPException

from app.metier import identification

logger = logging.getLogger(__name__)

routeur = APIRouter(prefix="/api/identification", tags=["identification"])


@routeur.post("")
def identifier(corps: dict = Body(...)):
    """
    Classe les logements par ressemblance avec une annonce.

    Corps attendu :
        {"criteres": {"surface": 144, "conso_ep": 216, ...},
         "tolerances": {"surface": 3},        (facultatif)
         "filtres": {"commune": "Mimizan"},   (facultatif)
         "sans_dpe": true}                    (facultatif : classe les parcelles)

    Renvoie l'entonnoir, le classement complet et le diagnostic. Aucun
    logement n'est ecarte : c'est tout l'interet (CDC F2).
    """
    try:
        combien = int(corps.get("combien") or 40)
        if not 1 <= combien <= 500:
            raise ValueError
    except (TypeError, ValueError):
        raise HTTPException(status_code=400,
                            detail="Nombre de résultats : un entier de 1 à 500.") from None
    # Sans DPE, l'annonce ne laisse que la surface et le terrain : on classe
    # les parcelles de la commune, et non plus ses diagnostics.
    sans_dpe = corps.get("sans_dpe", False)
    if not isinstance(sans_dpe, bool):
        raise HTTPException(status_code=400, detail="sans_dpe : vrai ou faux attendu.")
    chercher = identification.identifier_sans_dpe if sans_dpe else identification.identifier
    try:
        return chercher(
            criteres=corps.get("criteres") or {},
            tolerances=corps.get("tolerances"),
            filtres=corps.get("filtres"),
            combien=combien,
        )
    except ValueError as erreur:
        # Un chiffre illisible, une tolerance nulle : le message dit lequel.
        raise HTTPException(status_code=400, detail=str(erreur)) from erreur
