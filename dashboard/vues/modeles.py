"""Les fichiers des maquettes, construits à la demande et servis par Streamlit.

L'atelier (`atelier/`) calcule chaque type d'avion à partir de ses cotes ; ce
module en écrit les fichiers dans `static/modeles/`, que Streamlit sert sous
`app/static/modeles/`. Ils ne sont pas versionnés : une maquette se
reconstruit en moins d'une seconde, et son nom porte l'empreinte du code qui
l'a tracée.

Au premier passage, un fil d'exécution construit les 77 maquettes du relief
en arrière-plan. D'ici là, un avion dont la maquette manque prend celle du
représentant de sa catégorie : la page ne l'attend pas.

SÉCURITÉ. Un nom de fichier ne vient jamais d'une saisie : le code de type
est cherché dans le référentiel de l'atelier, qui refuse tout le reste.
"""

from __future__ import annotations

import base64
import logging
import os
import threading
from pathlib import Path

import streamlit as st

from atelier.avion import calculer, ecrire, nom_de_fichier
from atelier.gabarits import gabarits
from atelier.maillage import glb

logger = logging.getLogger(__name__)

#: Où s'écrivent les maquettes, et sous quelle adresse Streamlit les sert.
DOSSIER = Path(__file__).resolve().parents[1] / "static" / "modeles"
URL = "app/static/modeles"


def dossier() -> Path:
    """Le dossier des maquettes. `SKYTRACE_MODELES_DIR` le déplace : les tests
    écrivent ainsi dans un dossier temporaire, jamais dans le dépôt."""
    return Path(os.environ.get("SKYTRACE_MODELES_DIR") or DOSSIER)


#: Le représentant de chaque catégorie, quand la maquette d'un type manque encore.
REPRESENTANTS = {
    "monocouloir": "A320",
    "gros_porteur": "B77W",
    "jet_regional": "CRJ9",
    "turbopropulseur": "AT76",
}
PAR_DEFAUT = "A320"


def connu(code: object) -> bool:
    return isinstance(code, str) and code in gabarits()


def url(code: str, rendu: str) -> str:
    """L'adresse de la maquette, écrite si besoin.

    Si le dossier n'est pas inscriptible, la maquette voyage dans la page
    elle-même, encodée : plus lourd, mais rien ne casse.
    """
    try:
        return f"{URL}/{ecrire(code, rendu, dossier())}"
    except OSError:
        logger.warning("Maquette %s non écrite, envoyée dans la page", code)
        octets = glb(calculer(code, rendu).maillage)
        return "data:model/gltf-binary;base64," + base64.b64encode(octets).decode("ascii")


def prete(code: str, rendu: str = "maquette") -> bool:
    """Vrai si le fichier de cette maquette est déjà écrit."""
    return (dossier() / rendu / nom_de_fichier(code, rendu)).is_file()


def _tout_construire(rendu: str, ou: Path) -> None:
    for code in gabarits():
        try:
            ecrire(code, rendu, ou)
        except Exception:  # un type raté ne doit pas priver les autres
            logger.exception("Maquette %s impossible à construire", code)


@st.cache_resource(show_spinner=False)
def chauffer(rendu: str = "maquette") -> threading.Thread:
    """Lance, une fois par serveur, la construction de toutes les maquettes."""
    # Le dossier est lu une fois, au départ : le fil ne doit pas changer de cible en route.
    fil = threading.Thread(
        target=_tout_construire, args=(rendu, dossier()), daemon=True, name="atelier"
    )
    fil.start()
    return fil


def modele_du_relief(code: object, categorie: object) -> str:
    """La maquette d'un avion du relief : la sienne si elle est prête, sinon celle de sa catégorie."""
    if connu(code) and prete(code):
        return code
    return REPRESENTANTS.get(categorie, PAR_DEFAUT) if isinstance(categorie, str) else PAR_DEFAUT
