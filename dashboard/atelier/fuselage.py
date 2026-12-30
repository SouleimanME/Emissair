"""Le fuselage : nez, poste de pilotage, cylindre, cône arrière, hublots et portes.

Une section est une ellipse à deux demi-hauteurs (dessus, dessous) et une
demi-largeur, toutes fonctions de `s`, la distance au nez. Le nez est
elliptique en plan et pointe sous l'axe ; le cône arrière se relève vers le
haut, jusqu'à la tuyère du groupe auxiliaire. S'y ajoutent, selon l'avion,
la bosse du pont supérieur (747), un double pont plus étroit en haut (A380),
le carénage ventral sous l'emplanture (jets) ou les nacelles de train
latérales et le carénage dorsal (turbopropulseurs à aile haute).

Le poste de pilotage se place où le dessus du nez finit de monter : sur la
bosse pour un 747, entre les deux ponts pour un A380.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from atelier.gabarits import Gabarit
from atelier.maillage import Maillage, miroir, normaliser


def lisse(t):
    """Transition douce de 0 à 1 sur [0, 1]."""
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def bosse(s, debut: float, montee: float, fin: float, descente: float):
    """Un plateau à flancs doux : monte sur [debut, debut+montee], descend après `fin`."""
    return lisse((s - debut) / montee) * (1 - lisse((s - fin) / descente))


@dataclass
class Coque:
    """Le fuselage d'un gabarit, interrogeable en tout point de sa surface."""

    g: Gabarit
    x_nez: float
    corde_emplanture: float
    x_emplanture: float

    @property
    def longueur(self) -> float:
        return self.g.longueur

    def x(self, s):
        return self.x_nez - s

    def s(self, x):
        return self.x_nez - x

    def profil(self, s):
        """Demi-hauteur du dessus, du dessous (cotes z) et demi-largeur à la distance `s`."""
        g = self.g
        s = np.asarray(s, dtype=float)
        L, R = g.longueur, g.rayon
        haut, bas = g.hauteur_fuselage / 2, -g.hauteur_fuselage / 2
        pointe = -0.18 * g.hauteur_fuselage
        t = np.clip(s / g.nez, 0, 1)
        u = np.clip((s - (L - g.cone)) / g.cone, 0, 1)
        dessus = pointe + (haut - pointe) * (1 - (1 - t) ** 2.6) ** 0.6
        dessous = pointe + (bas - pointe) * (1 - (1 - t) ** 2.0) ** 0.5
        largeur = R * (1 - (1 - t) ** 2.0) ** 0.5
        # Le cône arrière : le dessous remonte, le dessus descend un peu.
        if g.helice:
            fin_dessus, fin_dessous = 0.36, 0.25
        elif g.position_moteurs == "arriere":
            fin_dessus, fin_dessous = 0.25, 0.12
        else:
            fin_dessus, fin_dessous = 0.30, 0.15
        hf = g.hauteur_fuselage
        dessus = np.where(u > 0, haut - (haut - fin_dessus * hf) * u**1.8, dessus)
        dessous = np.where(u > 0, bas + (fin_dessous * hf - bas) * lisse(u) ** 1.1, dessous)
        largeur = np.where(u > 0, R * (1 - 0.93 * u**1.5), largeur)
        return dessus, dessous, largeur

    def carenages(self, s):
        """Amplitude du carénage ventral (jets) et des nacelles de train latérales."""
        g = self.g
        c = self.corde_emplanture
        s_bord = self.s(self.x_emplanture + 0.25 * c)
        ventral = bosse(s, s_bord - 0.15 * c, 0.25 * c, s_bord + 1.05 * c, 0.5 * c)
        if g.helice or g.aile == "haute":
            ventral = ventral * (0.4 if g.aile == "basse" else 0.0)
        return ventral

    def points(self, s, theta) -> np.ndarray:
        """Points de la surface ; `s` et `theta` se diffusent (theta = 0 à gauche, π/2 en haut)."""
        g = self.g
        s, theta = np.broadcast_arrays(np.asarray(s, float), np.asarray(theta, float))
        dessus, dessous, largeur = self.profil(s)
        milieu = (dessus + dessous) / 2
        sin, cos = np.sin(theta), np.cos(theta)
        haut = np.maximum(sin, 0)
        bas = np.maximum(-sin, 0)
        y = largeur * cos
        z = np.where(sin >= 0, milieu + (dessus - milieu) * sin, milieu + (milieu - dessous) * sin)
        R = g.rayon
        if g.pont == "bosse":
            h = (
                0.45
                * R
                * bosse(
                    s, 0.025 * g.longueur, 0.07 * g.longueur, 0.31 * g.longueur, 0.1 * g.longueur
                )
            )
            z = z + h * haut**2.2
        if g.pont == "double":
            y = y * (1 - 0.07 * haut**2)
        ventral = self.carenages(s)
        y = y * (1 + 0.12 * ventral * bas**0.7)
        z = z - 0.12 * R * ventral * bas**2
        if g.aile == "haute":
            c = self.corde_emplanture
            s_bord = self.s(self.x_emplanture + 0.25 * c)
            dorsal = bosse(s, s_bord - 0.2 * c, 0.35 * c, s_bord + 0.95 * c, 0.6 * c)
            z = z + 0.2 * R * dorsal * haut**3
            # Les nacelles du train, de part et d'autre du bas du fuselage.
            flancs = bosse(s, s_bord + 0.1 * c, 0.4 * c, s_bord + 1.4 * c, 0.6 * c)
            y = y + np.sign(cos) * 0.32 * R * flancs * np.exp(-(((sin + 0.6) / 0.32) ** 2))
            z = z - 0.08 * R * flancs * bas**2
        return np.stack([self.x(s), y, z], axis=-1)

    def point(self, s: float, theta: float, decalage: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        """Un point de la surface et sa normale extérieure, éventuellement décalé."""
        p = self.points(s, theta)
        ds, dt = 0.01, 0.01
        a = self.points(s + ds, theta) - self.points(s - ds, theta)
        b = self.points(s, theta + dt) - self.points(s, theta - dt)
        n = normaliser(np.cross(a, b))
        dessus, dessous, _ = self.profil(s)
        axe = np.array([p[0], 0.0, (dessus + dessous) / 2])
        if np.dot(n, p - axe) < 0:
            n = -n
        return p + decalage * n, n

    def dessus(self, s: float) -> float:
        """Cote du dessus du fuselage, bosse comprise."""
        return float(self.points(s, math.pi / 2)[2])

    def dessous(self, s: float) -> float:
        return float(self.points(s, -math.pi / 2)[2])

    def stations(self, finesse: int) -> np.ndarray:
        g = self.g
        n_bout = 22 if finesse > 1 else 9
        pas = 1.0 if finesse > 1 else 5.0
        nez = g.nez * (np.arange(n_bout + 1) / n_bout) ** 1.7
        milieu = np.linspace(
            g.nez, g.longueur - g.cone, max(2, round((g.longueur - g.nez - g.cone) / pas))
        )
        cone = g.longueur - g.cone + g.cone * np.arange(1, n_bout + 1) / n_bout
        return np.unique(np.concatenate([nez, milieu, cone]))


def construire(m: Maillage, coque: Coque, finesse: int) -> None:
    """La coque, son bouchon arrière, ses vitrages et ses portes."""
    g = coque.g
    n_theta = 48 if finesse > 1 else 20
    theta = np.linspace(0, 2 * np.pi, n_theta, endpoint=False)
    s = coque.stations(finesse)
    G = coque.points(s[:, None], theta[None, :])
    m.nappe(G, pas_i=1, pas_j=2, decalage=0.012 * g.rayon)
    # La tuyère du groupe auxiliaire de puissance, au bout du cône.
    fin = G[-1]
    m.couvercle(fin, fin.mean(axis=0) + np.array([-0.05 * g.rayon, 0, 0]), "metal")
    m.polyligne(fin, ferme=True)
    poste(m, coque)
    if m.plan:
        hublots(m, coque)
        portes(m, coque)


# -- Poste de pilotage -----------------------------------------------------------


def _vitre(m: Maillage, coque: Coque, s0, s1, t0, t1, n: int = 5) -> None:
    """Une vitre : un carreau de surface entre deux distances et deux angles."""
    ss = np.linspace(s0, s1, n)
    tt = np.linspace(t0, t1, n)
    eps = 0.018 * coque.g.rayon
    G = np.array([[coque.point(a, b, eps)[0] for b in tt] for a in ss])
    m.nappe(G, ferme=False, matiere="vitrage", pas_i=0, pas_j=0, decalage=0)
    bord = np.concatenate([G[0, :], G[1:, -1], G[-1, -2::-1], G[-2:0:-1, 0]])
    m.polyligne(bord + 0.004 * coque.g.rayon, ferme=True)


def poste(m: Maillage, coque: Coque) -> None:
    """Le pare-brise et les vitres latérales, là où le dessus du nez finit de monter."""
    g = coque.g
    s = np.linspace(0, 0.2 * g.longueur, 240)
    haut = np.array([coque.dessus(v) for v in s])
    sommet = haut.max()
    R = g.rayon
    s_a = s[np.argmax(haut >= sommet - 0.5 * R)]
    s_b = s[np.argmax(haut >= sommet - 0.2 * R)]
    d = max(s_b - s_a, 0.3)
    deg = math.radians
    for signe in (1, -1):

        def angle(a, signe=signe):
            return deg(a) if signe > 0 else math.pi - deg(a)

        _vitre(m, coque, s_a, s_b, angle(67), angle(87))
        _vitre(m, coque, s_a + 0.12 * d, s_b + 0.12 * d, angle(46), angle(63))
        _vitre(m, coque, s_b - 0.02 * d, s_b + 0.38 * d, angle(30), angle(42), n=4)


# -- Hublots et portes -----------------------------------------------------------


def _pas_des_hublots(g: Gabarit) -> tuple[float, float, float]:
    """Pas, largeur et hauteur d'un hublot."""
    if g.helice:
        return 0.82, 0.30, 0.36
    if g.type.startswith("B78"):
        return 0.61, 0.27, 0.47
    if g.largeur < 3.4:
        return 0.62, 0.24, 0.32
    return (0.508 if g.nom.startswith("Boeing") else 0.533), 0.23, 0.33


def positions_des_portes(coque: Coque) -> list[tuple[float, float, float]]:
    """(distance au nez, largeur, hauteur) de chaque porte du pont principal."""
    g = coque.g
    L, avant = g.longueur, g.nez
    arriere = L - g.cone - 0.2
    if g.helice:
        return [(avant + 0.5, 1.25, 1.55), (arriere, 0.72, 1.5)]
    if not g.gros:
        portes = [(avant + 0.55, 0.81, 1.85), (arriere, 0.81, 1.85)]
        s_aile = coque.s(coque.x_emplanture)
        if g.largeur > 3.4:
            portes.append((s_aile, 0.51, 1.02))
            if L > 40:
                portes.append((s_aile + 1.1, 0.51, 1.02))
        return portes
    return [
        (avant + 0.7, 1.07, 1.93),
        (0.31 * L, 1.07, 1.93),
        (coque.s(coque.x_emplanture) + 1.1 * coque.corde_emplanture, 1.07, 1.93),
        (arriere, 1.07, 1.93),
    ]


def _cadre(coque: Coque, s: float, theta: float, largeur: float, hauteur: float, n: int = 10):
    """Un rectangle à coins ronds posé sur la surface, centré en (s, theta)."""
    R = max(coque.profil(s)[2], 0.3)
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    # Une superellipse : des coins arrondis, des côtés presque droits.
    cx = np.sign(np.cos(a)) * np.abs(np.cos(a)) ** 0.5
    cz = np.sign(np.sin(a)) * np.abs(np.sin(a)) ** 0.5
    eps = 0.016 * coque.g.rayon
    return np.array(
        [
            coque.point(s - largeur / 2 * u, theta + hauteur / 2 * v / R, eps)[0]
            for u, v in zip(cx, cz, strict=True)
        ]
    )


def _rangee(m: Maillage, coque: Coque, debut: float, fin: float, sin_theta: float, portes) -> None:
    g = coque.g
    pas, largeur, hauteur = _pas_des_hublots(g)
    theta = math.asin(sin_theta)
    for s in np.arange(debut, fin, pas):
        if any(abs(s - p) < l / 2 + 0.35 for p, l, _ in portes):
            continue
        for t in (theta, math.pi - theta):
            cadre = _cadre(coque, s, t, largeur, hauteur, 8)
            m.couvercle(cadre, cadre.mean(axis=0), "vitrage")
            m.polyligne(cadre, ferme=True)


def hublots(m: Maillage, coque: Coque) -> None:
    g = coque.g
    portes = positions_des_portes(coque)
    debut, fin = g.nez + 1.4, g.longueur - g.cone + 0.8
    if g.pont == "double":
        _rangee(m, coque, debut, fin, -0.02, portes)
        _rangee(m, coque, debut + 1.5, fin - 2.5, 0.6, [])
    else:
        _rangee(m, coque, debut, fin, 0.26 if not g.helice else 0.2, portes)
    if g.pont == "bosse":
        _rangee(m, coque, 0.09 * g.longueur, 0.3 * g.longueur, 0.86, [])


def portes(m: Maillage, coque: Coque) -> None:
    g = coque.g
    milieu = math.asin(0.05)
    for s, largeur, hauteur in positions_des_portes(coque):
        theta = milieu + (0.06 if hauteur < 1.2 else 0.0)
        for t in (theta, math.pi - theta):
            m.polyligne(_cadre(coque, s, t, largeur, hauteur, 16), ferme=True)
    if g.pont == "double":
        for s in (0.18 * g.longueur, 0.5 * g.longueur, 0.78 * g.longueur):
            for t in (math.asin(0.6), math.pi - math.asin(0.6)):
                m.polyligne(_cadre(coque, s, t, 1.07, 1.93, 16), ferme=True)


__all__ = ["Coque", "construire", "miroir", "positions_des_portes"]
