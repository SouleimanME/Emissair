"""Un avion en fil de fer, dessiné une fois : une image, sans rien à faire tourner.

La maquette « plan » de l'atelier est projetée sous un angle choisi. Ses arêtes
ne sont gardées que là où aucune face ne passe devant : c'est le calcul que
ferait une carte graphique, fait ici une seule fois, sur le serveur. L'accueil
montre ainsi la 3D du hangar sans charger une seule maquette.
"""

from __future__ import annotations

import math
from functools import cache
from urllib.parse import quote

import numpy as np

from atelier.avion import calculer
from vues.plan import Camera

#: Largeur de l'image, et finesse du tampon de profondeur, en points.
LARGEUR = 1400
MARGE = 14
#: Une arête à moins de cette distance d'une face est posée dessus, pas derrière.
JEU_M = 0.32


def _adresse(svg: str) -> str:
    """Le dessin en adresse `data:`, sans guillemet double : il vit dans un attribut HTML."""
    return "data:image/svg+xml," + quote(svg.replace('"', "'"), safe=" =:/'")


def _regard(cam: Camera) -> np.ndarray:
    e = math.radians(cam.elevation)
    return math.cos(e) * cam.loin - math.sin(e) * np.array([0.0, 0.0, 1.0])


def _profondeurs(tri: np.ndarray, taille: tuple[int, int]) -> np.ndarray:
    """Pour chaque point de l'image, la distance de la face la plus proche."""
    fond = np.full(taille[0] * taille[1], np.inf)
    cotes = np.linalg.norm(tri[:, :, :2] - np.roll(tri, 1, axis=1)[:, :, :2], axis=2).max(axis=1)
    bas = 0.0
    # Les triangles sont semés de points, d'autant plus qu'ils sont grands.
    for n in (2, 4, 8, 16, 32, 64, 128, 256, 512):
        groupe = tri[(cotes >= bas) & (cotes < n * 0.8)]
        bas = n * 0.8
        if not len(groupe):
            continue
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
        dedans = i + j <= n
        u, v = i[dedans] / n, j[dedans] / n
        poids = np.stack([1 - u - v, u, v], axis=1)
        for bloc in np.array_split(groupe, max(1, len(groupe) * len(poids) // 2_000_000)):
            p = np.einsum("kv,tvc->tkc", poids, bloc).reshape(-1, 3)
            x, y = np.rint(p[:, 0]).astype(int), np.rint(p[:, 1]).astype(int)
            ok = (x >= 0) & (x < taille[1]) & (y >= 0) & (y < taille[0])
            np.minimum.at(fond, y[ok] * taille[1] + x[ok], p[ok, 2])
    return fond.reshape(taille)


def _chemin(a: np.ndarray, b: np.ndarray) -> str:
    """Les arêtes visibles, mises bout à bout, en coordonnées relatives entières."""
    ecrit, ici = [], None
    for (x0, y0), (x1, y1) in zip(a.tolist(), b.tolist(), strict=True):
        if (x0, y0) == (x1, y1):
            continue
        if ici != (x0, y0):
            ecrit.append(f"M{x0} {y0}l")
        elif y1 - y0 >= 0 and x1 - x0 >= 0:
            ecrit.append(" ")
        ecrit.append(f"{x1 - x0}{' ' if y1 >= y0 else ''}{y1 - y0}")
        ici = (x1, y1)
        if ecrit[-1][0] != "-" and len(ecrit) > 1 and ecrit[-2][-1].isdigit():
            ecrit.insert(-1, " ")
    return "".join(ecrit)


def _projeter(code: str, elevation: float, azimut: float):
    """Les faces à l'écran, le cadre qui les contient, et de quoi y placer d'autres points."""
    m = calculer(code, "plan").maillage
    cam = Camera(elevation, azimut)
    axes = np.stack([cam.droite, -cam.haut, _regard(cam)], axis=1)
    tri = np.concatenate([(P @ axes)[T] for parts in m.faces.values() for P, T, _ in parts])
    coin = tri.reshape(-1, 3).min(axis=0)
    etendue = tri.reshape(-1, 3).max(axis=0) - coin
    echelle = (LARGEUR - 2 * MARGE) / etendue[0]
    hauteur = math.ceil(etendue[1] * echelle + 2 * MARGE)

    def a_l_ecran(points):
        q = points @ axes - np.array([coin[0], coin[1], 0.0])
        return q * np.array([echelle, echelle, 1.0]) + np.array([MARGE, MARGE, 0.0])

    ici = tri - np.array([coin[0], coin[1], 0.0])
    ici = ici * np.array([echelle, echelle, 1.0]) + np.array([MARGE, MARGE, 0.0])
    return m, _profondeurs(ici, (hauteur, LARGEUR)), hauteur, a_l_ecran


@cache
def fil_de_fer(code: str, elevation: float = 24, azimut: float = -36) -> tuple[str, int]:
    """L'image SVG (en adresse `data:`) de l'avion, et sa hauteur pour `LARGEUR` de large."""
    m, fond, hauteur, a_l_ecran = _projeter(code, elevation, azimut)
    traces = []
    for matiere, parts in m.traits.items():
        chemins = []
        for points, aretes in parts:
            q = a_l_ecran(points)
            a, b = q[aretes[:, 0]], q[aretes[:, 1]]
            vus = np.zeros(len(aretes))
            for t in (0.2, 0.5, 0.8):
                p = a + t * (b - a)
                x = np.clip(np.rint(p[:, 0]).astype(int), 0, LARGEUR - 1)
                y = np.clip(np.rint(p[:, 1]).astype(int), 0, hauteur - 1)
                vus += p[:, 2] < fond[y, x] + JEU_M
            garde = vus >= 2
            chemins.append(
                _chemin(np.rint(a[garde, :2]).astype(int), np.rint(b[garde, :2]).astype(int))
            )
        fort = matiere == "contour"
        traces.append(
            f'<path d="{"".join(chemins)}" stroke-width="{1.5 if fort else 0.8}" '
            f'opacity="{1 if fort else 0.62}"/>'
        )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {LARGEUR} {hauteur}">'
        f'<g fill="none" stroke="#EDE3C8" stroke-linejoin="round">{"".join(traces)}</g></svg>'
    )
    return _adresse(svg), hauteur


@cache
def profil_plein(code: str) -> tuple[str, int]:
    """La silhouette d'un avion vu de côté, nez à droite : un tracé SVG, et sa hauteur."""
    _, fond, hauteur, _ = _projeter(code, 0, 0)
    dessus, dessous = [], []
    for x in range(MARGE, LARGEUR - MARGE + 1, 7):
        pleins = np.flatnonzero(np.isfinite(fond[:, x]))
        if len(pleins):
            dessus.append(f"{x} {pleins[0]}")
            dessous.append(f"{x} {pleins[-1]}")
    return "M" + "L".join([*dessus, *reversed(dessous)]) + "Z", hauteur


#: Les avions de la petite scène d'approche : distance parcourue sur la pente, taille, type.
_EN_FILE = (
    (0.1, 0.075, "A20N"),
    (0.36, 0.105, "B77W"),
    (0.62, 0.085, "A20N"),
    (0.86, 0.095, "B738"),
)


def file_d_approche() -> str:
    """Quatre avions sur le plan de descente, chacun relié à son ombre : ce que montre Relief."""
    large, sol = 1200, 420
    x0, y0, x1 = 20, 70, 1130
    tuiles = []
    for part, taille, code in _EN_FILE:
        trace, haut = profil_plein(code)
        x, y = x0 + part * (x1 - x0), y0 + part * (sol - y0)
        tuiles.append(
            f'<path d="M{x:.0f} {y:.0f}V{sol}" stroke="#E8B45C" opacity=".45"/>'
            f'<ellipse cx="{x:.0f}" cy="{sol}" rx="{taille * 500:.0f}" ry="4" fill="#E8B45C" '
            'opacity=".35"/>'
            f'<g transform="translate({x:.0f} {y:.0f}) rotate(6) scale({taille}) '
            f'translate({-LARGEUR / 2:.0f} {-haut * 0.62:.0f})"><path d="{trace}" fill="#F1F4F6"/></g>'
        )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {large} 440">'
        '<defs><linearGradient id="p"><stop stop-color="#E8B45C" stop-opacity="0"/>'
        '<stop offset="1" stop-color="#E8B45C" stop-opacity=".42"/></linearGradient></defs>'
        f'<path d="M{x0} {y0 - 26}L{x1} {sol}L{x0} {y0 + 30}Z" fill="url(#p)"/>'
        f'<path d="M0 {sol}H{large}" stroke="#7F93A8" stroke-width="1"/>'
        f'<path d="M{x1 - 6} {sol}H{large}" stroke="#fff" stroke-width="5"/>{"".join(tuiles)}</svg>'
    )
    return _adresse(svg)
