"""Un écart à la normale vient-il des avions ou des antennes ? Le verdict, en une phrase.

Le modèle `fct_ecarts_verifies` décide, en suivant les vols de
l'aéroport loin de lui. Ce module ne fait que l'écrire, avec la météo du jour
quand elle a pu gêner les vols. Aucun modèle de langage : des règles fixes.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pandas as pd

from emissair import meteo

CONFIRME, ANTENNE = "confirme", "antenne"
INCERTAIN, INVERIFIABLE = "incertain", "inverifiable"


def _present(valeur: Any) -> bool:
    return valeur is not None and not pd.isna(valeur)


def verification(ligne: Mapping[str, Any]) -> str:
    """Ce que le contrôle a trouvé. Vide si l'entrepôt ne porte pas encore de verdict."""
    verdict = ligne.get("verdict")
    if not _present(verdict):
        return ""
    if _present(ligne.get("fermeture")):
        return f"Vérifié : {str(ligne['fermeture'])[:1].lower()}{str(ligne['fermeture'])[1:]}."
    if verdict == CONFIRME:
        part = round(100 * float(ligne["ecart_vols"]))
        sens = "plus" if part > 0 else "moins"
        return (
            f"Vérifié : ses vols étaient aussi {abs(part)}\u00a0% {sens} nombreux "
            "ailleurs dans le ciel."
        )
    if verdict == ANTENNE:
        return "Écarté : ses vols volaient normalement. L'antenne a changé, pas le trafic."
    if verdict == INCERTAIN:
        return "Non tranché : une partie de l'écart peut venir des antennes."
    return "Non vérifié : trop peu de ses vols sont suivis ailleurs pour trancher."


def constat(ligne: Mapping[str, Any]) -> str:
    """Le verdict, puis le temps qu'il faisait s'il a pu compter."""
    verdict = verification(ligne)
    if not _present(ligne.get("meteo_connue")) or not ligne.get("meteo_connue"):
        return verdict
    temps = meteo.explication(ligne)
    if temps == meteo.CALME:
        return verdict
    # Sans phénomène, la météo renvoyait à « la couverture du réseau, une
    # fermeture, une grève » : le verdict répond maintenant à cette question.
    if verdict and meteo.phenomene_lisible(ligne) is None:
        return verdict
    return f"{verdict} {temps}".strip()
