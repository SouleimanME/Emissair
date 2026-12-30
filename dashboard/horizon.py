"""La fin de chaque page : une piste de nuit, vue du cockpit à soixante mètres du sol.

Rien n'est placé à l'œil. Chaque feu est un point du terrain, en mètres devant
l'avion, projeté comme le ferait une caméra : les écarts réels d'une piste de
3 000 m sur 45 donnent seuls la perspective. On y retrouve la rampe d'approche
et sa barre, le seuil vert, les feux de bord, l'axe, et à gauche le PAPI : deux
blancs, deux rouges, l'avion est sur la bonne pente.

Le dessin est une image : il n'exécute rien, et le navigateur le garde.
"""

from __future__ import annotations

import random
from functools import cache
from urllib.parse import quote

LARGEUR, HAUTEUR = 1600, 460

#: La caméra : sa hauteur au-dessus du sol, et sa focale en pixels.
OEIL_M, FOCALE = 60.0, 980.0
#: Le seuil de piste, devant l'avion ; la longueur et la demi-largeur de la piste.
SEUIL_M, PISTE_M, DEMI_M = 420.0, 3000.0, 22.5

BLANC, VERT, ROUGE, AMBRE = "#FFF3DC", "#6CF0A4", "#FF5A5A", "#FFC46B"


def projeter(lateral_m: float, devant_m: float) -> tuple[float, float]:
    """Un point du sol à l'écran ; l'horizon est la ligne y = 0."""
    return (
        LARGEUR / 2 + FOCALE * lateral_m / devant_m,
        FOCALE * OEIL_M / devant_m,
    )


def _feu(lateral_m: float, devant_m: float, teinte: str, force: float = 1.0) -> str:
    x, y = projeter(lateral_m, devant_m)
    if not (-20 <= x <= LARGEUR + 20 and y <= HAUTEUR + 20):
        return ""
    rayon = min(5.5, max(0.7, force * 900 / devant_m))
    halo = (
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{3.4 * rayon:.1f}" fill="{teinte}" opacity=".16"/>'
        if rayon > 1.2
        else ""
    )
    return f'{halo}<circle cx="{x:.1f}" cy="{y:.1f}" r="{rayon:.1f}" fill="{teinte}"/>'


def _feux() -> list[str]:
    feux = []
    # La rampe d'approche : une barrette tous les 30 m, et la barre des 300 m.
    for devant in range(130, int(SEUIL_M), 30):
        feux += [_feu(x, devant, BLANC, 0.6) for x in (-2, 0, 2)]
    feux += [_feu(x, SEUIL_M - 150, BLANC, 0.6) for x in range(-15, 16, 3)]
    feux += [_feu(x, SEUIL_M, VERT, 1.1) for x in range(-22, 23, 4)]
    for m in range(0, int(PISTE_M) + 1, 60):
        # Les derniers 600 m de bord sont ambre, l'axe y vire au rouge.
        bord = AMBRE if m > PISTE_M - 600 else BLANC
        feux += [_feu(s * DEMI_M, SEUIL_M + m, bord, 1.15) for s in (-1, 1)]
        feux.append(_feu(0, SEUIL_M + m, ROUGE if m > PISTE_M - 300 else BLANC, 0.55))
    feux += [_feu(x, SEUIL_M + PISTE_M, ROUGE) for x in range(-20, 21, 8)]
    feux += [
        _feu(-DEMI_M - 15 - 9 * k, SEUIL_M + 300, ROUGE if k < 2 else BLANC, 1.9) for k in range(4)
    ]
    # Les villages de la plaine : toujours les mêmes, semés sous l'horizon.
    hasard = random.Random(389)  # noqa: S311 - un décor, pas un secret
    for _ in range(26):
        x, devant = hasard.uniform(-1, 1), hasard.uniform(5000, 24000)
        centre = x * devant * 0.8
        for _ in range(hasard.randint(4, 13)):
            feux.append(
                _feu(
                    centre + hasard.gauss(0, devant * 0.018),
                    max(3600, devant + hasard.gauss(0, 700)),
                    AMBRE,
                )
            )
    return feux


@cache
def piste() -> str:
    """L'image de la piste, prête pour l'attribut `src`."""
    coins = [
        projeter(-DEMI_M, SEUIL_M),
        projeter(DEMI_M, SEUIL_M),
        projeter(DEMI_M, SEUIL_M + PISTE_M),
        projeter(-DEMI_M, SEUIL_M + PISTE_M),
    ]
    contour = " ".join(f"{x:.1f},{y:.1f}" for x, y in coins)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {LARGEUR} {HAUTEUR}">'
        '<defs><linearGradient id="s" x2="0" y2="1"><stop stop-color="#2A2230"/>'
        '<stop offset=".12" stop-color="#141826"/><stop offset="1" stop-color="#050A12"/>'
        "</linearGradient></defs>"
        f'<rect width="{LARGEUR}" height="{HAUTEUR}" fill="url(#s)"/>'
        f'<polygon points="{contour}" fill="#070B13"/>{"".join(_feux())}</svg>'
    )
    return f"data:image/svg+xml,{quote(svg)}"
