"""La voilure : l'aile, ses bouts, ses carénages de rails, et les empennages.

L'aile est une suite de sections de profil supercritique (épais et cambré
vers l'arrière) le long d'une forme en plan à cassure : bord de fuite
presque droit près du fuselage, effilé au-delà, avec dièdre et vrillage.
Les bouts d'aile se construisent comme un prolongement qui se relève le
long d'un arc puis d'un segment droit ; seule leur géométrie change de l'un
à l'autre (sharklet raccordé en douceur, ailette d'A330 à angle vif, bout
courbe d'A350, cimeterre à double pointe du 737 MAX, barrière d'A320).
Le bout « rake » (787, 777-300ER) est, lui, une flèche accrue des derniers
mètres de l'aile.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from atelier.fuselage import Coque
from atelier.gabarits import Gabarit
from atelier.maillage import Maillage, miroir


def profil(n: int, epaisseur: float, cambrure: float = 0.0) -> np.ndarray:
    """Un profil fermé (x de 0 au bord d'attaque à 1 au bord de fuite, z), du dessus au dessous."""
    beta = np.linspace(0, np.pi, n)
    x = (1 - np.cos(beta)) / 2
    yt = (
        5
        * epaisseur
        * (0.2969 * np.sqrt(x) - 0.126 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4)
    )
    # Cambrure reportée vers l'arrière, comme celle d'un profil supercritique.
    p = 0.62
    yc = np.where(
        x < p,
        cambrure / p**2 * (2 * p * x - x**2),
        cambrure / (1 - p) ** 2 * (1 - 2 * p + 2 * p * x - x**2),
    )
    dessus = np.stack([x, yc + yt], -1)[::-1]
    dessous = np.stack([x, yc - yt], -1)[1:-1]
    return np.concatenate([dessus, dessous])


def _cote(points: np.ndarray, f: float, dessus: bool) -> np.ndarray:
    """Le point du profil à la fraction de corde `f`, dessus ou dessous."""
    n = (len(points) + 2) // 2
    moitie = (
        points[:n][::-1] if dessus else np.concatenate([points[n - 1 : n], points[n:], points[:1]])
    )
    return np.array([f, np.interp(f, moitie[:, 0], moitie[:, 1])])


@dataclass
class Aile:
    """La forme en plan d'une aile, et ses sections en tout point de l'envergure."""

    g: Gabarit
    z_emplanture: float
    y_bout: float
    n_profil: int

    def __post_init__(self):
        g = self.g
        self.b2 = g.envergure / 2
        self.cr, self.ck, self.ct = g.cordes
        self.yk = g.cassure * self.b2
        self.tan_ba = math.tan(math.radians(g.fleche_bord_attaque))
        self.tan_bf = math.tan(math.radians(g.fleche_bord_fuite_interieur))
        self.x_ba0 = 0.25 * self.cr
        self.y_rake = 0.9 * self.b2 if g.bout_aile == "rake" else None

    def corde(self, y):
        y = np.asarray(y, float)
        interieur = self.cr - y * (self.tan_ba - self.tan_bf)
        exterieur = self.ck + (self.ct - self.ck) * (y - self.yk) / (self.b2 - self.yk)
        c = np.where(y <= self.yk, interieur, exterieur)
        if self.y_rake is not None:
            cr_ = self.ck + (self.ct - self.ck) * (self.y_rake - self.yk) / (self.b2 - self.yk)
            u = np.clip((y - self.y_rake) / (self.b2 - self.y_rake), 0, 1)
            c = np.where(y > self.y_rake, cr_ * (1 - 0.72 * u**0.9), c)
        return c

    def bord_attaque(self, y):
        y = np.asarray(y, float)
        x = self.x_ba0 - y * self.tan_ba
        if self.y_rake is not None:
            extra = np.clip(y - self.y_rake, 0, None) * (
                math.tan(math.radians(self.g.fleche + 32)) - self.tan_ba
            )
            x = x - extra
        return x

    def hauteur(self, y):
        return self.z_emplanture + np.asarray(y, float) * math.tan(math.radians(self.g.diedre))

    def epaisseur(self, y) -> float:
        racine, bout = self.g.epaisseurs
        return racine + (bout - racine) * min(1.0, float(y) / self.b2)

    def section(self, y: float, points: np.ndarray | None = None) -> np.ndarray:
        """La section 3D à l'envergure `y` (côté gauche)."""
        if points is None:
            points = profil(self.n_profil, self.epaisseur(y), 0.02 if not self.g.helice else 0.025)
        c = float(self.corde(y))
        x_ba = float(self.bord_attaque(y))
        vrille = math.radians(-3.0 * y / self.b2)
        xs = (points[:, 0] - 0.25) * c
        zs = points[:, 1] * c
        xr = xs * math.cos(vrille) - zs * math.sin(vrille)
        zr = xs * math.sin(vrille) + zs * math.cos(vrille)
        return np.stack(
            [x_ba - 0.25 * c - xr, np.full_like(xr, y), float(self.hauteur(y)) + zr], -1
        )

    def point(self, y: float, f: float, dessus: bool) -> np.ndarray:
        points = profil(self.n_profil, self.epaisseur(y), 0.02 if not self.g.helice else 0.025)
        p = _cote(points, f, dessus)
        return self.section(y, p[None, :])[0]


def stations(aile: Aile, finesse: int, extra: tuple[float, ...] = ()) -> np.ndarray:
    n = 30 if finesse > 1 else 9
    u = np.linspace(0, 1, n)
    y = aile.y_bout * (1 - (1 - u) ** 1.25)
    return np.unique(np.concatenate([y, [aile.yk], [e for e in extra if 0 < e < aile.y_bout]]))


def construire_aile(m: Maillage, aile: Aile, finesse: int, extra: tuple[float, ...] = ()) -> None:
    ys = stations(aile, finesse, extra)
    G = np.array([aile.section(y) for y in ys])
    eps = 0.006 * aile.cr
    for P in (G, miroir(G)):
        m.nappe(P, pas_i=1, pas_j=2, decalage=eps)
    bout = G[-1]
    if aile.g.bout_aile in ("aucun", "rake"):
        for P in (bout, miroir(bout)):
            m.couvercle(P, P.mean(axis=0))
    else:
        bouts_d_aile(m, aile, finesse)
    if m.plan:
        gouvernes(m, aile)
    if not aile.g.helice:
        rails(m, aile, finesse)


def gouvernes(m: Maillage, aile: Aile) -> None:
    """Becs, volets, déporteurs et ailerons : leurs lignes de séparation sur l'extrados."""
    g, b2 = aile.g, aile.b2
    eps = 0.008 * aile.cr
    debut = (g.rayon + 0.2) / b2
    fin_volets = 0.65 if g.helice else 0.74
    lignes = [(0.74, debut, fin_volets), (0.78, fin_volets + 0.01, 0.95)]
    if not g.helice:
        lignes += [(0.13, debut + 0.05, 0.96), (0.6, debut, fin_volets)]
    for f, a, b in lignes:
        ys = np.linspace(a * b2, min(b, 0.98) * b2, 14)
        P = np.array([aile.point(y, f, True) for y in ys])
        P[:, 2] += eps
        for Q in (P, miroir(P)):
            m.polyligne(Q)
    separations = [debut, aile.yk / b2, 0.55, fin_volets, fin_volets + 0.01, 0.95]
    for eta in separations:
        y = eta * b2
        fs = np.linspace(0.6 if eta <= fin_volets and not g.helice else 0.74, 1.0, 5)
        P = np.array([aile.point(y, f, True) for f in fs])
        P[:, 2] += eps
        for Q in (P, miroir(P)):
            m.polyligne(Q)


def rails(m: Maillage, aile: Aile, finesse: int) -> None:
    """Les carénages des rails de volets, en forme de pirogue sous l'intrados."""
    g = aile.g
    etas = (0.24, 0.42, 0.56, 0.69) if g.gros else (0.27, 0.48, 0.66)
    n_long, n_tour = (14, 10) if finesse > 1 else (7, 6)
    tour = np.linspace(0, 2 * np.pi, n_tour, endpoint=False)
    for eta in etas:
        y = eta * aile.b2
        c = float(aile.corde(y))
        x0 = float(aile.bord_attaque(y)) - 0.5 * c
        x1 = float(aile.bord_attaque(y)) - 1.28 * c
        u = np.linspace(0, 1, n_long)
        rayon = np.sin(np.pi * u) ** 0.6
        sections = []
        for k, uu in enumerate(u):
            x = x0 + (x1 - x0) * uu
            f = min(1.0, (float(aile.bord_attaque(y)) - x) / c)
            z_haut = aile.point(y, f, False)[2] if f < 1 else aile.point(y, 1.0, False)[2]
            h, l = 0.11 * c * rayon[k], 0.035 * c * rayon[k] + 1e-3
            sections.append(
                np.stack(
                    [
                        np.full(n_tour, x),
                        y + l * np.cos(tour),
                        z_haut - h / 2 + h / 2 * np.sin(tour),
                    ],
                    -1,
                )
            )
        G = np.array(sections)
        for P in (G, miroir(G)):
            m.nappe(P, pas_i=3, pas_j=0, decalage=0.003 * c)


# -- Bouts d'aile ---------------------------------------------------------------


@dataclass
class Relevement:
    """Un prolongement relevé : arc de rayon `rayon` jusqu'à `angle`, puis `hauteur` totale."""

    hauteur: float
    angle: float
    rayon: float
    fleche: float
    corde_fin: float
    epaisseur: float = 0.09


def _trajet(depart: float, r: Relevement, n: int):
    """Points (y, z), tangentes et abscisses curvilignes d'un relèvement."""
    a0, a1 = math.radians(depart), math.radians(r.angle)
    signe = 1 if a1 >= a0 else -1
    dz_arc = r.rayon * abs(math.cos(a0) - math.cos(a1))
    reste = max(0.0, abs(r.hauteur) - dz_arc)
    droit = reste / max(abs(math.sin(a1)), 0.2)
    longueur_arc = r.rayon * abs(a1 - a0)
    total = longueur_arc + droit
    pts, tangentes, abscisses = [], [], []
    for k in range(n):
        l = total * k / (n - 1)
        if l <= longueur_arc and longueur_arc > 0:
            a = a0 + signe * l / r.rayon
            y = r.rayon * (math.sin(a) - math.sin(a0)) * signe
            z = r.rayon * (math.cos(a0) - math.cos(a)) * signe
        else:
            a = a1
            y_arc = r.rayon * (math.sin(a1) - math.sin(a0)) * signe
            z_arc = r.rayon * (math.cos(a0) - math.cos(a1)) * signe
            d = l - longueur_arc
            y, z = y_arc + d * math.cos(a1), z_arc + d * math.sin(a1)
        pts.append((y, z))
        tangentes.append((math.cos(a), math.sin(a)))
        abscisses.append(l)
    return np.array(pts), np.array(tangentes), np.array(abscisses)


def etendue(r: Relevement, depart: float) -> float:
    """Largeur horizontale occupée par un relèvement."""
    pts, _, _ = _trajet(depart, r, 24)
    return float(pts[:, 0].max())


def releve(m: Maillage, aile: Aile, r: Relevement, finesse: int, avance: float = 0.0) -> None:
    """Un prolongement relevé (ou abaissé) au bout de l'aile."""
    n = 16 if finesse > 1 else 7
    y0 = aile.y_bout
    c0 = float(aile.corde(y0))
    x0 = float(aile.bord_attaque(y0)) + avance * c0
    z0 = float(aile.hauteur(y0))
    pts, tangentes, abscisses = _trajet(aile.g.diedre, r, n)
    forme = profil(aile.n_profil, r.epaisseur, 0.0)
    total = abscisses[-1] or 1.0
    sections = []
    for (dy, dz), (ty, tz), l in zip(pts, tangentes, abscisses, strict=True):
        u = l / total
        c = c0 * (1 - (1 - r.corde_fin) * (u**0.7))
        x_ba = x0 - l * math.tan(math.radians(r.fleche))
        normale = np.array([-tz, ty])
        sections.append(
            np.stack(
                [
                    x_ba - forme[:, 0] * c,
                    y0 + dy + forme[:, 1] * c * normale[0],
                    z0 + dz + forme[:, 1] * c * normale[1],
                ],
                -1,
            )
        )
    G = np.array(sections)
    for P in (G, miroir(G)):
        m.nappe(P, pas_i=2, pas_j=3, decalage=0.006 * c0)
        m.couvercle(P[-1], P[-1].mean(axis=0))


def releves(g: Gabarit) -> list[tuple[Relevement, float]]:
    """Les prolongements d'un type de bout d'aile, avec leur avancée de bord d'attaque."""
    s = g.envergure
    if g.bout_aile == "sharklet":
        h = 0.068 * s
        return [(Relevement(h, 82, 0.35 * h, 55, 0.3), 0.0)]
    if g.bout_aile == "courbe":
        h = 0.055 * s
        return [(Relevement(h, 72, 1.0 * h, 58, 0.22), 0.0)]
    if g.bout_aile == "ailette":
        if g.pont == "bosse":
            h = 0.028 * s
            return [(Relevement(h, 61, 0.12 * h, 45, 0.35), 0.0)]
        if g.gros:
            h = 0.045 * s
            return [(Relevement(h, 76, 0.12 * h, 45, 0.35), 0.0)]
        h = 0.066 * s if g.largeur > 3.4 else 0.057 * s
        return [(Relevement(h, 80, (0.45 if g.largeur > 3.4 else 0.2) * h, 48, 0.32), 0.0)]
    if g.bout_aile == "cimeterre":
        h = 0.066 * s
        return [
            (Relevement(h, 80, 0.4 * h, 50, 0.3), 0.0),
            (Relevement(-0.36 * h, -58, 0.05 * h, 40, 0.25, 0.08), 0.12),
        ]
    if g.bout_aile == "barriere":
        h = 0.016 * s
        return [
            (Relevement(h, 90, 0.02 * h, 62, 0.3, 0.06), -0.3),
            (Relevement(-0.7 * h, -90, 0.02 * h, 25, 0.3, 0.06), -0.3),
        ]
    return []


def bouts_d_aile(m: Maillage, aile: Aile, finesse: int) -> None:
    for r, avance in releves(aile.g):
        releve(m, aile, r, finesse, avance)


def bout_de_l_aile(g: Gabarit) -> float:
    """Envergure (demi) où s'arrête l'aile proprement dite, avant son bout relevé."""
    b2 = g.envergure / 2
    largeurs = [etendue(r, g.diedre) for r, _ in releves(g) if r.hauteur > 0]
    return b2 - (max(largeurs) if largeurs else 0.0)


# -- Empennages -------------------------------------------------------------------


def _surface_portante(
    m: Maillage,
    racine: np.ndarray,
    bout: np.ndarray,
    corde_racine: float,
    corde_bout: float,
    epaisseur: float,
    epaisseur_axe: np.ndarray,
    n_profil: int,
    n_envergure: int,
    symetrique: bool,
) -> np.ndarray:
    """Une surface trapézoïdale entre deux bords d'attaque, profil symétrique."""
    forme = profil(n_profil, epaisseur, 0.0)
    sections = []
    for u in np.linspace(0, 1, n_envergure):
        ba = racine + (bout - racine) * u
        c = corde_racine + (corde_bout - corde_racine) * u
        sections.append(
            ba[None, :]
            + np.outer(-forme[:, 0] * c, [1.0, 0.0, 0.0])
            + np.outer(forme[:, 1] * c, epaisseur_axe)
        )
    G = np.array(sections)
    for P in (G, miroir(G)) if symetrique else (G,):
        m.nappe(P, pas_i=1, pas_j=2, decalage=0.006 * corde_racine)
        m.couvercle(P[-1], P[-1].mean(axis=0))
    return G


@dataclass
class Empennage:
    x_derive: float
    z_derive: float
    hauteur_derive: float
    corde_derive: float
    corde_derive_bout: float
    fleche_derive: float

    def bord_attaque(self, u: float) -> np.ndarray:
        x = self.x_derive - u * self.hauteur_derive * math.tan(math.radians(self.fleche_derive))
        return np.array([x, 0.0, self.z_derive + u * self.hauteur_derive])

    def corde(self, u: float) -> float:
        return self.corde_derive + (self.corde_derive_bout - self.corde_derive) * u


def empennages(m: Maillage, coque: Coque, z_sol: float, finesse: int) -> Empennage:
    """La dérive (avec sa dorsale) et le plan horizontal, selon la formule d'empennage."""
    g = coque.g
    n_profil = 20 if finesse > 1 else 10
    n_env = 9 if finesse > 1 else 4
    t = g.empennage == "t"
    s_bf = g.longueur - 0.04 * g.cone
    z_sommet = z_sol + g.hauteur
    # Pied de dérive : sur le dessus du cône, un peu enfoui.
    corde_essai = 0.9 * (z_sommet - coque.dessus(s_bf - 0.4 * g.cone))
    s_ba = s_bf - corde_essai * (1.0 if t else 0.92)
    z_pied = min(coque.dessus(s_ba), coque.dessus(s_bf)) - 0.12 * g.rayon
    hauteur = z_sommet - z_pied
    corde = (1.0 if t else 0.9) * hauteur if not g.helice else 1.05 * hauteur
    fleche = 30 if g.helice else (44 if t else 39)
    corde_bout = corde * (0.72 if t else 0.36)
    emp = Empennage(coque.x(s_bf) + corde, z_pied, hauteur, corde, corde_bout, fleche)
    # La longueur publiée va du nez au point le plus en arrière : le bord de
    # fuite de la dérive (et, en T, celui du plan qu'elle porte) n'y dépasse pas.
    arriere = min(emp.bord_attaque(1)[0] - corde_bout, emp.bord_attaque(0)[0] - corde)
    if g.empennage != "classique":
        _, bout_h, corde_h, _ = geometrie_du_plan(coque, emp)
        arriere = min(arriere, bout_h[0] - 0.32 * corde_h)
    if arriere < coque.x(g.longueur):
        emp = replace(emp, x_derive=emp.x_derive + coque.x(g.longueur) - arriere)
    racine = emp.bord_attaque(0)
    bout = emp.bord_attaque(1)
    derive = _surface_portante(
        m, racine, bout, corde, corde_bout, 0.11, np.array([0.0, 1.0, 0.0]), n_profil, n_env, False
    )
    if m.plan:
        ligne = derive[:, :, :].copy()
        k = int(0.3 * (len(ligne[0]) // 2))
        for cote in (k, -k - 1):
            m.polyligne(ligne[:, cote] + np.array([0, 0.01, 0]) * np.sign(ligne[0, cote, 1] or 1))
    if not g.helice:
        # La dorsale : un filet qui prolonge le bord d'attaque vers l'avant.
        ba = racine + np.array([0.0, 0.0, 0.08 * g.rayon])
        _surface_portante(
            m,
            ba + np.array([0.45 * corde, 0, 0]),
            emp.bord_attaque(0.14) + np.array([0.02 * corde, 0, 0]),
            0.5 * corde,
            0.05 * corde,
            0.05,
            np.array([0.0, 1.0, 0.0]),
            n_profil,
            3,
            False,
        )
    plan_horizontal(m, coque, emp, n_profil, n_env)
    return emp


def geometrie_du_plan(coque: Coque, emp: Empennage):
    """Emplanture, bout, corde et dièdre du plan horizontal, selon la formule d'empennage."""
    g = coque.g
    t = g.empennage == "t"
    if t:
        u_plan = 1.0
    elif g.empennage == "croix":
        u_plan = 0.42
    else:
        u_plan = None
    if g.helice:
        demi = 0.14 * g.envergure
    elif t:
        demi = 0.15 * g.envergure
    else:
        demi = (0.19 if g.pont == "double" else 0.18) * g.envergure
    corde_h = 2 * (2 * demi) / 4.6 / (1 + 0.32)
    fleche_h = (g.fleche + 4) if not g.helice else 7
    if u_plan is None:
        s_h = g.longueur - 0.42 * g.cone
        dessus, dessous, _ = coque.profil(s_h)
        racine_h = np.array([coque.x(s_h) + 0.35 * corde_h, 0.0, float(dessus + dessous) / 2])
        diedre = 6 if not g.helice else 3
    else:
        ba = emp.bord_attaque(u_plan)
        racine_h = np.array([ba[0] - 0.05 * emp.corde(u_plan), 0.0, ba[2]])
        corde_h = min(corde_h, 0.95 * emp.corde(u_plan))
        diedre = -1 if t else 0
    bout_h = racine_h + np.array(
        [-demi * math.tan(math.radians(fleche_h)), demi, demi * math.tan(math.radians(diedre))]
    )
    # Bas sur le cône, le plan avance si son bout dépassait la queue.
    depasse = coque.x(g.longueur) - (bout_h[0] - 0.32 * corde_h)
    if u_plan is None and depasse > 0:
        racine_h, bout_h = racine_h + [depasse, 0, 0], bout_h + [depasse, 0, 0]
    return racine_h, bout_h, corde_h, diedre


def plan_horizontal(m: Maillage, coque: Coque, emp: Empennage, n_profil: int, n_env: int) -> None:
    """Le plan horizontal : bas sur le cône, au sommet de la dérive (T) ou à mi-hauteur (croix)."""
    racine_h, bout_h, corde_h, _ = geometrie_du_plan(coque, emp)
    plan_h = _surface_portante(
        m,
        racine_h,
        bout_h,
        corde_h,
        0.32 * corde_h,
        0.1,
        np.array([0.0, 0.0, 1.0]),
        n_profil,
        n_env,
        True,
    )
    if m.plan:
        k = int(0.28 * (len(plan_h[0]) // 2))
        ligne = plan_h[:, k] + np.array([0, 0, 0.01 * corde_h])
        for Q in (ligne, miroir(ligne)):
            m.polyligne(Q)
