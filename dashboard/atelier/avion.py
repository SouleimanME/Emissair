"""L'assemblage d'un avion, ses repères, et la mise en cache de ses fichiers.

L'ordre compte : le fuselage, puis l'aile et les moteurs ; la hauteur du sol
s'en déduit (le bas du fuselage, des nacelles ou des hélices doit garder sa
distance), puis la dérive, dont le sommet est à la hauteur publiée de
l'avion au-dessus de ce sol ; enfin le train, qui descend jusqu'au sol.

Le repère est centré sur le quart de corde de l'emplanture, l'axe du
fuselage à z = 0. Les fichiers portent une empreinte du code et du
référentiel : une maquette modifiée change de nom, et aucun navigateur ne
garde l'ancienne en cache.
"""

from __future__ import annotations

import hashlib
import math
import os
import tempfile
from dataclasses import dataclass, field
from functools import cache, lru_cache
from pathlib import Path

import numpy as np

from atelier import fuselage, train
from atelier.fuselage import Coque
from atelier.gabarits import REFERENTIEL, Gabarit, gabarits
from atelier.maillage import Maillage, glb
from atelier.propulsion import (
    bras,
    mat,
    nacelles_arriere,
    nacelles_sous_l_aile,
    reacteur,
    turbopropulseurs,
)
from atelier.voilure import Aile, bout_de_l_aile, construire_aile, empennages

RENDUS = ("plan", "maquette")

NOMS_DES_BOUTS = {
    "barriere": "Barrière de bout d'aile",
    "sharklet": "Sharklet",
    "ailette": "Ailette",
    "cimeterre": "Ailette double",
    "rake": "Bout d'aile en flèche",
    "courbe": "Ailette courbe",
}


@dataclass
class Maquette:
    g: Gabarit
    maillage: Maillage
    z_sol: float
    x_nez: float
    x_queue: float
    reperes: dict[str, list[float]] = field(default_factory=dict)


def modeler(g: Gabarit, rendu: str = "plan") -> Maquette:
    """La maquette complète d'un gabarit."""
    finesse = 2 if rendu == "plan" else 1
    n_profil = 22 if finesse > 1 else 9
    m = Maillage(rendu)
    x_nez = g.position_aile * g.longueur
    cr, ck, _ = g.cordes
    coque = Coque(g, x_nez, cr, 0.0)
    fuselage.construire(m, coque, finesse)

    hf = g.hauteur_fuselage / 2
    z_aile = -0.62 * hf if g.aile == "basse" else 0.98 * hf
    aile = Aile(g, z_aile, bout_de_l_aile(g), n_profil)
    if g.helice:
        nacelles = turbopropulseurs(m, g, aile, finesse)
    elif g.position_moteurs == "aile":
        nacelles = nacelles_sous_l_aile(g, aile)
        for nac in nacelles:
            reacteur(m, g, nac, finesse)
            mat(m, g, aile, nac, n_profil)
    else:
        nacelles = nacelles_arriere(g, coque)
        for nac in nacelles:
            reacteur(m, g, nac, finesse)
            bras(m, g, coque, nac, n_profil)
    construire_aile(m, aile, finesse, tuple(n.y for n in nacelles))

    # Le sol : sous le fuselage, sous les nacelles, sous les pales.
    s_aile = coque.s(0.0)
    z_sol = coque.dessous(s_aile) - train.garde_au_sol(g)
    for nac in nacelles:
        if g.helice:
            z_sol = min(z_sol, nac.z - g.diametre_moteur / 2 - 0.35)
        elif g.position_moteurs == "aile":
            z_sol = min(z_sol, nac.z - nac.rayon - 0.45)
    emp = empennages(m, coque, z_sol, finesse)

    x_principal = -0.3 * cr if not g.helice else -0.35 * ck
    y_principal = (0.09 if g.gros else 0.108) * g.envergure

    def z_intrados(y: float) -> float:
        return float(aile.point(y, 0.5, False)[2])

    ancres = []
    if m.plan:
        ancres = train.construire(
            m, coque, x_principal, y_principal, nacelles, z_intrados, z_sol, finesse
        )

    maquette = Maquette(g, m, z_sol, x_nez, x_nez - g.longueur)
    maquette.reperes = reperes(g, coque, aile, nacelles, emp, ancres, z_sol)
    return maquette


def reperes(g, coque, aile, nacelles, emp, ancres, z_sol) -> dict[str, list[float]]:
    """Les points où s'accrochent les légendes du plan."""
    s_poste = min(g.nez * 0.55, 0.12 * g.longueur)
    r = {
        "Poste de pilotage": coque.point(s_poste, math.radians(60))[0],
        "Fuselage": coque.point(0.62 * g.longueur, math.radians(50))[0],
        "Aile": aile.point(0.62 * aile.b2, 0.45, True),
        "Dérive": emp.bord_attaque(0.62) + np.array([-0.4 * emp.corde(0.62), 0, 0]),
        "Empennage horizontal": coque.point(g.longueur - 0.3 * g.cone, 0.0)[0]
        + np.array([0, 0.12 * g.envergure, 0]),
    }
    if g.bout_aile in NOMS_DES_BOUTS:
        bout = aile.point(aile.y_bout, 0.6, True)
        r[NOMS_DES_BOUTS[g.bout_aile]] = bout + np.array([0, 0.2, 0.025 * g.envergure])
    if nacelles:
        nac = nacelles[-1]
        nom = "Hélice" if g.helice else "Réacteur"
        r[nom] = np.array([nac.x_avant, nac.y, nac.z - (0.6 if g.helice else 1.0) * nac.rayon])
    if len(ancres) > 1:
        principal = ancres[1]
        r["Train d'atterrissage"] = np.array(
            [principal[0], principal[1], (principal[2] + z_sol) / 2]
        )
    if g.pont == "bosse":
        r["Pont supérieur"] = coque.point(0.2 * g.longueur, math.radians(80))[0]
    if g.pont == "double":
        r["Double pont"] = coque.point(0.4 * g.longueur, math.radians(70))[0]
    # Les repères des pièces paires vont sur le flanc droit (y < 0) : celui que
    # montrent la vue de côté et les trois-quarts.
    paires = {"Aile", "Empennage horizontal", "Réacteur", "Hélice", "Train d'atterrissage"}
    paires.add(NOMS_DES_BOUTS.get(g.bout_aile, ""))
    for nom in paires & r.keys():
        r[nom] = np.array([r[nom][0], -abs(r[nom][1]), r[nom][2]])
    return {k: [round(float(v), 3) for v in p] for k, p in r.items()}


# -- Fichiers -------------------------------------------------------------------------


@cache
def empreinte() -> str:
    """L'empreinte du code de l'atelier et du référentiel."""
    h = hashlib.sha256()
    for chemin in sorted(Path(__file__).parent.glob("*.py")):
        h.update(chemin.read_bytes())
    h.update(REFERENTIEL.read_bytes())
    return h.hexdigest()[:10]


@lru_cache(maxsize=16)
def calculer(code: str, rendu: str) -> Maquette:
    if rendu not in RENDUS:
        raise ValueError(rendu)
    return modeler(gabarits()[code], rendu)


def nom_de_fichier(code: str, rendu: str) -> str:
    if code not in gabarits() or rendu not in RENDUS:
        raise KeyError(code)
    return f"{code}-{empreinte()}.glb"


def ecrire(code: str, rendu: str, dossier: Path) -> str:
    """Écrit la maquette si elle manque ; rend le chemin relatif au dossier."""
    nom = nom_de_fichier(code, rendu)
    cible = Path(dossier) / rendu / nom
    if not cible.exists():
        cible.parent.mkdir(parents=True, exist_ok=True)
        octets = glb(calculer(code, rendu).maillage)
        # Écriture atomique : un visiteur ne lit jamais un fichier à moitié écrit.
        fd, provisoire = tempfile.mkstemp(dir=cible.parent, suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(octets)
        os.replace(provisoire, cible)
        for ancien in cible.parent.glob(f"{code}-*.glb"):
            if ancien.name != nom:
                ancien.unlink(missing_ok=True)
    return f"{rendu}/{nom}"
