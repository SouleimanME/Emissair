"""Le train d'atterrissage, sorti : jambes, contrefiches, bogies et roues.

Le train avant porte deux roues côte à côte, à environ un huitième de la
longueur derrière le nez. Le train principal se place juste derrière le
centre de gravité : sous l'emplanture pour les jets (deux jambes, trois sur
l'A340 avec une jambe centrale, quatre sur le 747 et l'A380, deux sous
l'aile et deux sous le fuselage), dans les nacelles des turbopropulseurs
qui l'y logent, dans les flancs du fuselage pour les ATR et le Dornier 328.
Une jambe porte deux roues, ou un bogie de quatre ou six.
"""

from __future__ import annotations

import math

import numpy as np

from atelier.fuselage import Coque
from atelier.gabarits import Gabarit
from atelier.maillage import Maillage
from atelier.propulsion import Nacelle, train_dans_nacelle


def rayon_de_roue(g: Gabarit) -> float:
    return float(np.clip(0.15 * g.largeur, 0.36, 0.7))


def roue(m: Maillage, centre: np.ndarray, rayon: float, largeur: float, n: int) -> None:
    """Un pneu (tore aplati) et sa jante, d'axe y."""
    phi = np.linspace(0, 2 * np.pi, n, endpoint=False)
    # Profil du pneu dans le plan (rayon, y) : flanc arrondi, bande plate.
    a = np.linspace(0, 2 * np.pi, 10, endpoint=False)
    r_tore = 0.78 * rayon + 0.22 * rayon * np.cos(a)
    y_tore = 0.5 * largeur * np.sign(np.sin(a)) * np.abs(np.sin(a)) ** 0.6
    G = np.stack(
        [
            centre[0] + r_tore[None, :] * np.cos(phi)[:, None],
            centre[1] + np.broadcast_to(y_tore[None, :], (n, len(a))),
            centre[2] + r_tore[None, :] * np.sin(phi)[:, None],
        ],
        -1,
    )
    m.nappe(G, matiere="metal", pas_i=2, pas_j=5, decalage=0.01 * rayon, trait="contour")
    for cote in (1, -1):
        jante = np.stack(
            [
                centre[0] + 0.56 * rayon * np.cos(phi),
                np.full(n, centre[1] + cote * 0.36 * largeur),
                centre[2] + 0.56 * rayon * np.sin(phi),
            ],
            -1,
        )
        m.couvercle(jante, centre + np.array([0, cote * 0.3 * largeur, 0]), "coque")
        m.polyligne(jante, ferme=True)


def tige(m: Maillage, a, b, rayon: float, n: int = 8) -> None:
    """Un cylindre entre deux points."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    axe = b - a
    longueur = np.linalg.norm(axe)
    if longueur < 1e-6:
        return
    axe /= longueur
    aide = np.array([1.0, 0, 0]) if abs(axe[0]) < 0.9 else np.array([0, 1.0, 0])
    u = np.cross(axe, aide)
    u /= np.linalg.norm(u)
    v = np.cross(axe, u)
    phi = np.linspace(0, 2 * np.pi, n, endpoint=False)
    anneau = rayon * (np.cos(phi)[:, None] * u + np.sin(phi)[:, None] * v)
    G = np.array([a + anneau, b + anneau])
    m.nappe(G, matiere="metal", pas_i=1, pas_j=2, decalage=0.002, trait="contour")


def jambe(
    m: Maillage, haut: np.ndarray, z_sol: float, rayon: float, roues: int, finesse: int
) -> None:
    """Une jambe et ses roues, posées au sol."""
    n = 20 if finesse > 1 else 10
    largeur = 0.62 * rayon
    z_axe = z_sol + rayon
    ecart = 0.5 * largeur + 0.08 * rayon
    if roues == 2:
        tige(m, haut, [haut[0], haut[1], z_axe], 0.1 * rayon)
        tige(m, [haut[0], haut[1] - ecart, z_axe], [haut[0], haut[1] + ecart, z_axe], 0.07 * rayon)
        for dy in (-ecart - 0.05 * rayon, ecart + 0.05 * rayon):
            roue(m, np.array([haut[0], haut[1] + dy, z_axe]), rayon, largeur, n)
        return
    essieux = roues // 2
    pas = 2.15 * rayon
    xs = haut[0] + pas * (np.arange(essieux) - (essieux - 1) / 2)
    z_poutre = z_axe + 0.12 * rayon
    tige(m, haut, [haut[0], haut[1], z_poutre], 0.12 * rayon)
    tige(m, [xs[0], haut[1], z_poutre], [xs[-1], haut[1], z_poutre], 0.08 * rayon)
    # La contrefiche, vers l'avant.
    tige(
        m,
        [haut[0] + 0.4 * (haut[2] - z_poutre), haut[1], haut[2]],
        [haut[0], haut[1], z_poutre + 0.6 * (haut[2] - z_poutre)],
        0.05 * rayon,
    )
    for x in xs:
        tige(m, [x, haut[1] - ecart, z_axe], [x, haut[1] + ecart, z_axe], 0.06 * rayon)
        for dy in (-ecart - 0.05 * rayon, ecart + 0.05 * rayon):
            roue(m, np.array([x, haut[1] + dy, z_axe]), rayon, largeur, n)


def construire(
    m: Maillage,
    coque: Coque,
    x_principal: float,
    y_principal: float,
    nacelles: list[Nacelle],
    z_aile,
    z_sol: float,
    finesse: int,
) -> list[np.ndarray]:
    """Tout le train ; rend les points d'ancrage (avant, puis principal gauche)."""
    g = coque.g
    r = rayon_de_roue(g)
    # Train avant.
    s_avant = max(0.12 * g.longueur, g.nez * 0.85)
    haut_avant = np.array([coque.x(s_avant), 0.0, coque.dessous(s_avant) + 0.05 * g.rayon])
    jambe(m, haut_avant, z_sol, 0.62 * r, 2, finesse)
    # Train principal.
    ancres = [haut_avant]
    if train_dans_nacelle(g):
        positions = [
            (nac.x_avant - 0.62 * nac.longueur, nac.y, nac.z - 0.4 * nac.rayon)
            for nac in nacelles
            if nac.y > 0  # la boucle ci-dessous fait le côté droit en miroir
        ]
    elif g.aile == "haute":
        s = coque.s(x_principal)
        positions = [(x_principal, 0.62 * g.rayon, coque.dessous(s) + 0.25 * g.rayon)]
    else:
        positions = [(x_principal, y_principal, float(z_aile(y_principal)) - 0.05)]
    for x, y, z in positions:
        for signe in (1, -1):
            haut = np.array([x, signe * y, z])
            jambe(m, haut, z_sol, r, g.roues if g.jambes == 2 else 4, finesse)
        ancres.append(np.array([x, y, z]))
    if g.jambes == 4:
        # Les jambes de fuselage, un peu en arrière, sous le ventre.
        s = coque.s(x_principal - 2.4 * r)
        for signe in (1, -1):
            haut = np.array(
                [x_principal - 2.4 * r, signe * 0.5 * g.rayon, coque.dessous(s) + 0.2 * g.rayon]
            )
            jambe(m, haut, z_sol, r, g.roues, finesse)
    if g.jambes == 3 and g.roues_centre:
        s = coque.s(x_principal - 1.5 * r)
        haut = np.array([x_principal - 1.5 * r, 0.0, coque.dessous(s) + 0.2 * g.rayon])
        jambe(m, haut, z_sol, 0.9 * r, g.roues_centre, finesse)
    return ancres


def garde_au_sol(g: Gabarit) -> float:
    """Hauteur du bas du fuselage au-dessus du sol, train sorti."""
    if g.helice:
        return 0.24 * g.largeur if g.aile == "haute" else 0.36 * g.largeur
    if g.position_moteurs == "arriere":
        return 0.3 * g.largeur
    return 0.33 * g.largeur + (0.25 if g.gros else 0.0)


__all__ = ["construire", "garde_au_sol", "rayon_de_roue", "math"]
