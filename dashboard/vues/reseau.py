"""Le monde dessiné par ses vols : chaque trait est une liaison vue de bout en bout.

Les terres sont une trame de points, posés là où `terres.geojson` (Natural
Earth, domaine public) dit qu'il y a un sol ; les traits suivent le grand
cercle, la route la plus courte sur le globe. L'ensemble est une image SVG
écrite côté serveur : pas de carte à charger, rien à exécuter.

SÉCURITÉ. Les noms de villes viennent d'OurAirports : ils passent par `texte`.
Tout le reste est fait de nombres.
"""

from __future__ import annotations

import json
import math
from functools import cache
from pathlib import Path
from urllib.parse import quote

import numpy as np
import pandas as pd

from vues.dessins import texte

TERRES = Path(__file__).resolve().parents[1] / "static" / "carte" / "terres.geojson"

#: Le cadre : du sud de la Nouvelle-Zélande au nord de la Norvège, là où l'on vole.
SUD, NORD = -48.0, 71.0
LARGEUR = 1600
#: Une projection équirectangulaire, étirée comme à 40 degrés de latitude.
_PAR_DEGRE = LARGEUR / 360
_ETIREMENT = 1.0 / math.cos(math.radians(36))
HAUTEUR = round((NORD - SUD) * _PAR_DEGRE * _ETIREMENT)
#: Un point de la trame tous les deux degrés environ.
PAS = 9.0

#: Villes nommées sur la carte, et leur distance minimale : loin l'une de l'autre.
NOMS_MAX, ECART_KM = 6, 4200


def projeter(lat: float, lon: float) -> tuple[float, float]:
    return (lon + 180) * _PAR_DEGRE, (NORD - lat) * _PAR_DEGRE * _ETIREMENT


@cache
def trame() -> str:
    """Les terres, en points : le tracé SVG d'une grille coupée aux côtes."""
    anneaux = []
    for f in json.loads(TERRES.read_text(encoding="utf-8"))["features"]:
        g = f["geometry"]
        polygones = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        anneaux += [np.asarray(a, dtype=float)[:, :2] for p in polygones for a in p]
    debut = np.concatenate([a[:-1] for a in anneaux])
    fin = np.concatenate([a[1:] for a in anneaux])
    points = []
    for rang in range(int(HAUTEUR / PAS)):
        y = (rang + 0.5) * PAS
        lat = NORD - y / (_PAR_DEGRE * _ETIREMENT)
        # Les côtes que croise ce parallèle : entre la première et la deuxième,
        # la terre ; entre la deuxième et la troisième, la mer ; et ainsi de suite.
        croise = (debut[:, 1] <= lat) != (fin[:, 1] <= lat)
        a, b = debut[croise], fin[croise]
        lons = np.sort(a[:, 0] + (lat - a[:, 1]) / (b[:, 1] - a[:, 1]) * (b[:, 0] - a[:, 0]))
        xs = np.arange(PAS / 2 * (1 + rang % 2), LARGEUR, PAS)
        dedans = np.searchsorted(lons, xs / _PAR_DEGRE - 180) % 2 == 1
        points += [f"M{x:.0f} {y:.0f}h0" for x in xs[dedans]]
    return "".join(points)


def grand_cercle(a: tuple[float, float], b: tuple[float, float]) -> list[list[tuple]]:
    """La route la plus courte entre deux points, coupée au passage de l'antiméridien."""
    u, v = (_vecteur(*p) for p in (a, b))
    angle = math.acos(max(-1.0, min(1.0, float(u @ v))))
    if angle < 1e-6:
        return []
    n = max(2, math.ceil(math.degrees(angle) / 4))
    morceaux, precedent = [[]], None
    for k in range(n + 1):
        t = k / n
        p = (math.sin((1 - t) * angle) * u + math.sin(t * angle) * v) / math.sin(angle)
        lat, lon = math.degrees(math.asin(p[2])), math.degrees(math.atan2(p[1], p[0]))
        if precedent is not None and abs(lon - precedent) > 180:
            morceaux.append([])
        morceaux[-1].append(projeter(lat, lon))
        precedent = lon
    return [m for m in morceaux if len(m) > 1]


def _vecteur(lat: float, lon: float) -> np.ndarray:
    lat, lon = math.radians(lat), math.radians(lon)
    return np.array([math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)])


def _villes(liaisons: pd.DataFrame) -> list[tuple[str, float, float]]:
    """Les bouts des liaisons les plus suivies, éloignés les uns des autres."""
    gardees: list[tuple[str, float, float]] = []
    for li in liaisons.itertuples():
        ici = _vecteur(li.lat_a, li.lon_a)
        loin = all(
            6371 * math.acos(max(-1.0, min(1.0, float(ici @ _vecteur(lat, lon))))) > ECART_KM
            for _, lat, lon in gardees
        )
        if loin:
            gardees.append((str(li.ville_a).split(" (")[0], li.lat_a, li.lon_a))
        if len(gardees) == NOMS_MAX:
            break
    return gardees


def reseau(liaisons: pd.DataFrame) -> str:
    """La carte : `vols`, `lat_a`, `lon_a`, `ville_a`, `lat_b`, `lon_b`, du plus au moins suivi."""
    fort = float(liaisons["vols"].max())
    traits = []
    # Les plus suivies en dernier, donc au-dessus.
    for li in liaisons.iloc[::-1].itertuples():
        part = math.sqrt(li.vols / fort)
        for m in grand_cercle((li.lat_a, li.lon_a), (li.lat_b, li.lon_b)):
            chemin = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in m)
            traits.append(
                f'<path d="{chemin}" stroke-width="{0.5 + 1.9 * part:.1f}" '
                f'opacity="{0.22 + 0.7 * part:.2f}"/>'
            )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {LARGEUR} {HAUTEUR}">'
        f'<path d="{trame()}" stroke="#4C6C93" stroke-width="3.6" stroke-linecap="round"/>'
        f'<g fill="none" stroke="#FF78A9" stroke-linecap="round">{"".join(traits)}</g></svg>'
    )
    noms = []
    for nom, lat, lon in _villes(liaisons.head(150)):
        x, y = projeter(lat, lon)
        cote = ' class="a-gauche"' if x > 0.8 * LARGEUR else ""
        noms.append(
            f'<p{cote} style="left:{100 * x / LARGEUR:.1f}%;top:{100 * y / HAUTEUR:.1f}%">'
            f"{texte(nom)}</p>"
        )
    legende = f"Les {len(liaisons)} liaisons les plus suivies, tracées sur le monde."
    return (
        f'<div class="reseau"><div><img alt="{legende}" '
        f'src="data:image/svg+xml,{quote(svg)}"><div aria-hidden="true">{"".join(noms)}</div>'
        "</div></div>"
    )
