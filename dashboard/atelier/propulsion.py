"""La propulsion : réacteurs à soufflante, turbopropulseurs et leurs mâts.

Un réacteur est une nacelle de révolution creuse (lèvre d'entrée, capot,
tuyère du flux froid), une soufflante au fond de l'entrée (cône et pales
vrillées), et derrière, le capot du générateur et son cône d'éjection.
Les 737 Classic et NG ont une entrée aplatie en bas ; 787, 747-8 et 737 MAX
des chevrons en sortie. Les réacteurs arrière (CRJ, ERJ, MD-80, 717) ont un
capot long à flux mélangé.

Un turbopropulseur est une nacelle profilée sous l'aile haute (ou sur l'aile
basse), devant laquelle tournent un cône et des pales en cimeterre, plus
larges vers le pied. Le train principal se loge dans la nacelle pour les
Dash 8 et les turbopropulseurs à aile basse.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from atelier.fuselage import Coque, lisse
from atelier.gabarits import CHEVRONS, NACELLES_APLATIES, Gabarit
from atelier.maillage import Maillage, miroir
from atelier.voilure import Aile, profil


@dataclass
class Nacelle:
    """Où est une nacelle : avant, centre, longueur, rayon, côté gauche."""

    x_avant: float
    y: float
    z: float
    longueur: float
    rayon: float


def train_dans_nacelle(g: Gabarit) -> bool:
    return g.helice and (g.aile == "basse" or g.type.startswith("DH8"))


def _revolution(profil_ar: np.ndarray, n: int, aplati: bool = False) -> np.ndarray:
    """Grille d'une surface de révolution autour de x, depuis un profil (avancée, rayon)."""
    phi = np.linspace(0, 2 * np.pi, n, endpoint=False)
    a, r = profil_ar[:, 0:1], profil_ar[:, 1:2]
    y = r * np.cos(phi)[None, :]
    z = r * np.sin(phi)[None, :]
    if aplati:
        bas = np.minimum(np.sin(phi), 0)[None, :]
        facteur = 1 - 0.16 * (1 - lisse(a / (0.6 * a.max()))) * (-bas)
        z = np.where(z < 0, z * facteur, z)
    return np.stack([-np.broadcast_to(a, y.shape), y, z], -1)


def _place(G: np.ndarray, x: float, y: float, z: float) -> np.ndarray:
    return G + np.array([x, y, z])


def lame(m: Maillage, ba0, ba1, c0, c1, epaisseur, axe, n_profil: int, matiere: str = "coque"):
    """Une lame profilée (mât, bras) entre deux bords d'attaque."""
    forme = profil(n_profil, 0.12, 0.0)
    axe = np.asarray(axe, float)
    sections = []
    for ba, c in ((np.asarray(ba0, float), c0), (np.asarray(ba1, float), c1)):
        rel = epaisseur / max(c, 1e-3) / 0.12
        sections.append(
            ba[None, :]
            + np.outer(-forme[:, 0] * c, [1.0, 0, 0])
            + np.outer(forme[:, 1] * c * rel, axe)
        )
    G = np.array(sections)
    m.nappe(G, matiere=matiere, pas_i=1, pas_j=0, decalage=0.003 * max(c0, c1))
    return G


def soufflante(m: Maillage, f: float, x_avant: float, centre: np.ndarray, finesse: int) -> None:
    """Le cône et les pales de la soufflante, au fond de l'entrée d'air."""
    a_f = 0.27 * f
    n = 28 if finesse > 1 else 14
    cone = np.array(
        [[0.05 * f, 0.0], [0.1 * f, 0.07 * f], [0.17 * f, 0.13 * f], [a_f + 0.04 * f, 0.185 * f]]
    )
    G = _place(_revolution(cone, n), x_avant, centre[0], centre[1])
    m.nappe(G, matiere="metal", pas_i=1, pas_j=4, decalage=0.004 * f, trait="contour")
    # Le disque du fond, qui ferme la vue dans la nacelle.
    disque = np.array([[a_f + 0.06 * f, 0.185 * f], [a_f + 0.06 * f, 0.5 * f]])
    m.nappe(
        _place(_revolution(disque, n), x_avant, centre[0], centre[1]),
        matiere="vitrage",
        pas_i=0,
        pas_j=0,
    )
    if not m.plan:
        return
    pales = 20 if f >= 1.8 else 28
    rayons = np.linspace(0.19 * f, 0.495 * f, 5)
    for k in range(pales):
        psi = 2 * np.pi * k / pales
        er = np.array([0.0, math.cos(psi), math.sin(psi)])
        et = np.array([0.0, -math.sin(psi), math.cos(psi)])
        ex = np.array([-1.0, 0.0, 0.0])
        bords = []
        for r in rayons:
            u = (r - rayons[0]) / (rayons[-1] - rayons[0])
            beta = math.radians(62 - 30 * u)
            corde = (0.16 - 0.03 * u) * f
            c = np.array([x_avant - a_f, centre[0], centre[1]]) + r * er
            d = corde / 2 * (math.cos(beta) * ex + math.sin(beta) * et)
            bords.append((c - d, c + d))
        G = np.array([[a, b] for a, b in bords])
        m.nappe(G, ferme=False, matiere="metal", pas_i=0, pas_j=0, decalage=0)
        contour = np.concatenate([G[:, 0], G[::-1, 1]])
        m.polyligne(contour, ferme=True)


def reacteur(m: Maillage, g: Gabarit, nac: Nacelle, finesse: int) -> None:
    """Un réacteur à soufflante complet, côté gauche et son symétrique."""
    f = g.diametre_moteur
    L = nac.longueur
    long = g.position_moteurs == "arriere"
    n = 36 if finesse > 1 else 12
    capot = np.array(
        [
            [0.0, 0.56 * f],
            [0.035 * f, 0.6 * f],
            [0.12 * f, 0.625 * f],
            [0.35 * L, 0.64 * f],
            [0.75 * L, 0.6 * f],
            [L, 0.535 * f],
            [L, 0.505 * f],
            [0.6 * L, 0.5 * f],
            [0.25 * f, 0.5 * f],
            [0.06 * f, 0.505 * f],
            [0.015 * f, 0.53 * f],
        ]
    )
    aplati = g.type in NACELLES_APLATIES
    for signe in (1, -1):
        centre = np.array([nac.y * signe, nac.z])
        G = _place(_revolution(capot, n, aplati), nac.x_avant, centre[0], centre[1])
        m.nappe(G, ferme=True, pas_i=1, pas_j=3, decalage=0.006 * f)
        # Le bord de la lèvre et la sortie : les traits forts du dessin.
        for i in (0, 5):
            m.polyligne(G[i] + 0.004 * f, ferme=True)
        soufflante(m, f, nac.x_avant, centre, finesse)
        if long:
            cone = np.array(
                [[L - 0.05 * f, 0.33 * f], [L + 0.25 * f, 0.18 * f], [L + 0.42 * f, 0.03 * f]]
            )
        else:
            cone = np.array(
                [
                    [0.9 * L, 0.37 * f],
                    [L + 0.5 * f, 0.28 * f],
                    [L + 0.5 * f, 0.24 * f],
                    [L + 0.52 * f, 0.2 * f],
                    [L + 0.95 * f, 0.025 * f],
                ]
            )
        Gc = _place(_revolution(cone, n), nac.x_avant, centre[0], centre[1])
        m.nappe(Gc, ferme=True, matiere="metal", pas_i=1, pas_j=3, decalage=0.005 * f)
        if g.type in CHEVRONS:
            chevrons(m, f, L, nac.x_avant, centre, 14 if f > 2 else 12)


def chevrons(
    m: Maillage, f: float, L: float, x_avant: float, centre: np.ndarray, nombre: int
) -> None:
    """Les dents de scie de la tuyère du flux froid."""
    P, T = [], []
    for k in range(nombre):
        a0 = 2 * np.pi * k / nombre
        a1 = 2 * np.pi * (k + 1) / nombre
        am = (a0 + a1) / 2
        r, rp = 0.52 * f, 0.495 * f
        base0 = [x_avant - L, centre[0] + r * math.cos(a0), centre[1] + r * math.sin(a0)]
        base1 = [x_avant - L, centre[0] + r * math.cos(a1), centre[1] + r * math.sin(a1)]
        pointe = [
            x_avant - L - 0.08 * f,
            centre[0] + rp * math.cos(am),
            centre[1] + rp * math.sin(am),
        ]
        P += [base0, base1, pointe]
        T.append((3 * k, 3 * k + 1, 3 * k + 2))
        m.polyligne(np.array([base0, pointe, base1]))
    m.surface(np.array(P), np.array(T))


def mat(m: Maillage, g: Gabarit, aile: Aile, nac: Nacelle, n_profil: int) -> None:
    """Le mât qui accroche un réacteur sous l'aile."""
    f = g.diametre_moteur
    y = nac.y
    c = float(aile.corde(y))
    x_ba = float(aile.bord_attaque(y))
    z_aile = float(aile.point(y, 0.3, False)[2])
    bas = [nac.x_avant - 0.18 * nac.longueur, y, nac.z + 0.55 * f]
    haut = [x_ba + 0.15 * c, y, z_aile + 0.05 * c]
    for signe in (1, -1):
        b = np.array(bas) * [1, signe, 1]
        h = np.array(haut) * [1, signe, 1]
        lame(m, b, h, nac.longueur + 0.35 * f, 0.85 * c, 0.09 * f, [0, 1, 0], n_profil)


def nacelles_sous_l_aile(g: Gabarit, aile: Aile) -> list[Nacelle]:
    f = g.diametre_moteur
    L = 1.6 * f
    nacelles = []
    for eta in g.moteurs_sur_l_aile:
        y = eta * aile.b2
        c = float(aile.corde(y))
        z_aile = float(aile.point(y, 0.25, False)[2])
        x_avant = float(aile.bord_attaque(y)) + 0.78 * L + 0.05 * c
        nacelles.append(Nacelle(x_avant, y, z_aile - 0.62 * f - 0.06 * f, L, 0.62 * f))
    return nacelles


def nacelles_arriere(g: Gabarit, coque: Coque) -> list[Nacelle]:
    f = g.diametre_moteur
    L = 2.4 * f
    s = g.longueur - 0.98 * g.cone
    _, _, largeur = coque.profil(s + 0.4 * L)
    y = float(largeur) + 0.64 * f + 0.35 * f
    z = 0.42 * g.hauteur_fuselage / 2
    return [Nacelle(coque.x(s), y, z, L, 0.64 * f)]


def bras(m: Maillage, g: Gabarit, coque: Coque, nac: Nacelle, n_profil: int) -> None:
    """Le bras horizontal qui porte un réacteur arrière."""
    f = g.diametre_moteur
    s = coque.s(nac.x_avant - 0.3 * nac.longueur)
    _, _, largeur = coque.profil(s)
    for signe in (1, -1):
        ba0 = np.array([nac.x_avant - 0.25 * nac.longueur, signe * float(largeur) * 0.8, nac.z])
        ba1 = np.array([nac.x_avant - 0.3 * nac.longueur, signe * (nac.y - 0.5 * f), nac.z])
        lame(m, ba0, ba1, 0.62 * nac.longueur, 0.5 * nac.longueur, 0.12 * f, [0, 0, 1], n_profil)


# -- Turbopropulseurs ---------------------------------------------------------------


def turbopropulseurs(m: Maillage, g: Gabarit, aile: Aile, finesse: int) -> list[Nacelle]:
    """Nacelles, cônes et hélices ; rend les nacelles (côté gauche)."""
    Dp = g.diametre_moteur
    dn = 0.29 * Dp
    n_tour = 24 if finesse > 1 else 14
    n_long = 20 if finesse > 1 else 9
    nacelles = []
    for eta in g.moteurs_sur_l_aile:
        y = eta * aile.b2
        c = float(aile.corde(y))
        x_ba = float(aile.bord_attaque(y))
        x_helice = x_ba + 0.95 * c
        recul = 0.75 if train_dans_nacelle(g) else 0.25
        x_fin = x_ba - c - recul * c
        if g.aile == "haute":
            z = float(aile.point(y, 0.3, False)[2]) - 0.3 * dn
        else:
            z = float(aile.hauteur(y)) + 0.12 * dn
        longueur = x_helice - x_fin
        u = np.linspace(0, 1, n_long)
        avant = np.clip((0.22 - u) / 0.22, 0, 1)
        forme = np.where(u < 0.22, np.sqrt(1 - avant**2) * 0.55 + 0.45, 1.0)
        forme = np.where(u > 0.62, 1 - 0.75 * lisse((u - 0.62) / 0.38), forme)
        phi = np.linspace(0, 2 * np.pi, n_tour, endpoint=False)
        G = np.stack(
            [
                np.broadcast_to((x_helice - u * longueur)[:, None], (n_long, n_tour)),
                y + (dn / 2) * forme[:, None] * np.cos(phi)[None, :],
                z + (0.6 * dn) * forme[:, None] * np.sin(phi)[None, :],
            ],
            -1,
        )
        for P in (G, miroir(G)):
            m.nappe(P, pas_i=2, pas_j=3, decalage=0.01 * dn)
            m.couvercle(P[-1], P[-1].mean(axis=0) + np.array([-0.05 * dn, 0, 0]))
        nac = Nacelle(x_helice, y, z, longueur, 0.6 * dn)
        nacelles.append(nac)
        for signe in (1, -1):
            helice(m, g, np.array([x_helice, signe * y, z]), dn, finesse, sens=signe)
    return nacelles


def helice(m: Maillage, g: Gabarit, moyeu: np.ndarray, dn: float, finesse: int, sens: int) -> None:
    """Le cône et les pales d'une hélice, dans le plan x = moyeu."""
    Dp = g.diametre_moteur
    n = 20 if finesse > 1 else 12
    cone = np.array(
        [[-0.5 * dn, 0.0], [-0.38 * dn, 0.18 * dn], [-0.18 * dn, 0.34 * dn], [0.02 * dn, 0.42 * dn]]
    )
    G = _revolution(cone, n) + moyeu
    m.nappe(G, matiere="metal", pas_i=1, pas_j=4, decalage=0.005 * dn, trait="contour")
    rh, rp = 0.36 * dn, Dp / 2
    rayons = np.linspace(rh, rp, 8 if finesse > 1 else 4)
    for k in range(g.pales):
        psi = 2 * np.pi * k / g.pales + 0.3
        er = np.array([0.0, math.cos(psi), math.sin(psi)])
        et = np.array([0.0, -math.sin(psi), math.cos(psi)]) * sens
        ex = np.array([1.0, 0.0, 0.0])
        bords = []
        for r in rayons:
            u = (r - rh) / (rp - rh)
            corde = Dp * 0.09 * (1 - 0.6 * u) * (0.75 + 0.25 * math.sin(math.pi * min(1, u * 1.6)))
            beta = math.radians(48 - 28 * u)
            fleche = 0.07 * Dp * u**2
            c = moyeu + r * er - fleche * et + np.array([0.04 * dn, 0, 0])
            d = corde / 2 * (math.cos(beta) * et + math.sin(beta) * ex)
            bords.append((c - d, c + d))
        P = np.array([[a, b] for a, b in bords])
        m.nappe(P, ferme=False, matiere="metal", pas_i=0, pas_j=0, decalage=0)
        m.polyligne(np.concatenate([P[:, 0], P[::-1, 1]]), ferme=True)
