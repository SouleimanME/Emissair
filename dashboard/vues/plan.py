"""Le plan coté d'un avion : une feuille de dessin technique, en trois dimensions.

La maquette « plan » de l'atelier (faces sombres, traits clairs) est posée dans
une vue orthographique, sous l'un de quatre angles. Autour d'elle, ce qu'un
dessinateur y ajoute : les cotes de longueur, d'envergure et de hauteur, avec
leurs lignes d'attache et leurs tirets, et les légendes, rangées en deux
colonnes de part et d'autre de l'avion et reliées à leur pièce par une ligne de
rappel coudée.

Tout se calcule ici, côté serveur : deck.gl ne reçoit que des traits et des
textes déjà placés. Les légendes sont placées pour l'angle choisi ; si le
visiteur fait tourner la scène, elles suivent leurs pièces.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pydeck as pdk
from pydeck.types import String as Litteral

from atelier.avion import calculer
from atelier.gabarits import Gabarit, gabarits
from socle.texte import decimal
from socle.theme import rgb
from vues import modeles
from vues.fond import Carte

#: Les angles de vue : (libellé, élévation, azimut). L'azimut 0 regarde l'avion
#: par son flanc droit, le nez à droite ; -90 le regarde de face.
ANGLES = {
    "trois_quarts": ("Trois-quarts", 24, -36),
    "cote": ("De côté", 0, 0),
    "face": ("De face", 0, -90),
    "dessus": ("De dessus", 90, 0),
}

#: Les encres du plan : ses traits, les cotes, le fond des légendes. Le papier
#: et son quadrillage sont dans `client/rubriques.css`.
TRAIT = "#EDE3C8"
COTE = "#9FC3E6"
FOND_ETIQUETTE = "#0E1D2D"

#: Écart minimal entre deux légendes d'une même colonne, en pixels.
ECART_LEGENDES = 30


# -- Géométrie de l'écran ---------------------------------------------------------------


@dataclass(frozen=True)
class Camera:
    """Une caméra orthographique d'OrbitView : ses deux axes à l'écran, en coordonnées du monde."""

    elevation: float
    azimut: float

    @property
    def droite(self) -> np.ndarray:
        a = math.radians(self.azimut)
        return np.array([math.cos(a), -math.sin(a), 0.0])

    @property
    def loin(self) -> np.ndarray:
        a = math.radians(self.azimut)
        return np.array([math.sin(a), math.cos(a), 0.0])

    @property
    def haut(self) -> np.ndarray:
        e = math.radians(self.elevation)
        return math.cos(e) * np.array([0.0, 0.0, 1.0]) + math.sin(e) * self.loin

    def ecran(self, p) -> tuple[float, float]:
        p = np.asarray(p, dtype=float)
        return float(p @ self.droite), float(p @ self.haut)

    def deplacer(self, p, dx: float, dy: float) -> list[float]:
        """Le point qui tombe à (dx, dy) de `p` à l'écran, à la même profondeur."""
        q = np.asarray(p, dtype=float) + dx * self.droite + dy * self.haut
        return [round(float(v), 3) for v in q]


def boite(g: Gabarit, mq) -> np.ndarray:
    """Les huit coins de la boîte qui contient l'avion, train sorti."""
    xs = (mq.x_queue, mq.x_nez)
    ys = (-g.envergure / 2, g.envergure / 2)
    zs = (mq.z_sol, mq.z_sol + g.hauteur)
    return np.array([[x, y, z] for x in xs for y in ys for z in zs])


@dataclass(frozen=True)
class Cadre:
    """Où regarde la caméra, à quel zoom, et où tombent les deux colonnes de légendes."""

    cible: list[float]
    zoom: float
    #: Abscisses à l'écran (en unités du monde) des colonnes de gauche et de droite.
    gauche: float
    droite: float


def largeur_texte(texte: str, taille: int = 13) -> float:
    """Largeur approchée d'une légende encadrée, en pixels (Archivo, cadre compris)."""
    return 0.56 * taille * len(texte) + 18


def cadrer(
    points: np.ndarray, cam: Camera, ecran: tuple[float, float], marges: tuple[float, float]
) -> Cadre:
    """Le zoom et la cible qui font tenir l'avion et ses cotes, les marges des légendes en sus.

    `marges` : la place à réserver à gauche et à droite, en pixels.
    """
    sx, sy = zip(*(cam.ecran(p) for p in points), strict=True)
    x0, x1, y0, y1 = min(sx), max(sx), min(sy), max(sy)
    place_x = ecran[0] - sum(marges)
    place_y = ecran[1] - 64  # le chiffre des cotes, dessous
    zoom = math.log2(min(place_x / max(x1 - x0, 1), place_y / max(y1 - y0, 1)))
    px = 2**-zoom
    cx = (x0 - marges[0] * px + x1 + marges[1] * px) / 2
    centre = points.mean(axis=0)
    sx_c, sy_c = cam.ecran(centre)
    cible = cam.deplacer(centre, cx - sx_c, (y0 + y1) / 2 - sy_c)
    return Cadre(cible, zoom, x0 - 44 * px, x1 + 44 * px)


# -- Les cotes -------------------------------------------------------------------------


@dataclass(frozen=True)
class Cote:
    debut: np.ndarray
    fin: np.ndarray
    #: Direction des lignes d'attache, du point mesuré vers la ligne de cote.
    attache: np.ndarray
    recul: float
    texte: str


def metres(valeur: float) -> str:
    return f"{decimal(valeur, 2)}\u00a0m"


def cotes(g: Gabarit, mq, angle: str) -> list[Cote]:
    """Les dimensions qu'on peut lire sous cet angle, posées hors de l'avion."""
    sol, haut = mq.z_sol, mq.z_sol + g.hauteur
    demi, nez, queue = g.envergure / 2, mq.x_nez, mq.x_queue
    d = 0.09 * max(g.longueur, g.envergure)
    bas, gauche, devant = np.array([0, 0, -1.0]), np.array([-1.0, 0, 0]), np.array([1.0, 0, 0])
    a_droite = np.array([0, -1.0, 0])
    longueur = metres(g.longueur)
    envergure = metres(g.envergure)
    hauteur = metres(g.hauteur)
    if angle == "cote":
        return [
            Cote(np.array([queue, 0, sol]), np.array([nez, 0, sol]), bas, d, longueur),
            Cote(np.array([queue, 0, sol]), np.array([queue, 0, haut]), gauche, d, hauteur),
        ]
    if angle == "face":
        return [
            Cote(np.array([0, demi, sol]), np.array([0, -demi, sol]), bas, d, envergure),
            Cote(np.array([0, -demi, sol]), np.array([0, -demi, haut]), a_droite, d, hauteur),
        ]
    if angle == "dessus":
        return [
            Cote(np.array([queue, -demi, sol]), np.array([nez, -demi, sol]), a_droite, d, longueur),
            Cote(np.array([nez, demi, sol]), np.array([nez, -demi, sol]), devant, d, envergure),
        ]
    return [
        Cote(np.array([queue, -demi, sol]), np.array([nez, -demi, sol]), a_droite, d, longueur),
        Cote(np.array([nez, demi, sol]), np.array([nez, -demi, sol]), devant, d, envergure),
        Cote(np.array([queue, 0, sol]), np.array([queue, 0, haut]), gauche, d, hauteur),
    ]


def traits_de_cote(cote: Cote, cam: Camera, unite_px: float) -> tuple[list, dict]:
    """La ligne de cote, ses attaches et ses deux tirets obliques ; son texte au milieu."""
    decale = cote.attache * cote.recul
    a, b = cote.debut + decale, cote.fin + decale
    depasse = cote.attache * 6 * unite_px
    chemins = [
        [cote.debut + cote.attache * 4 * unite_px, a + depasse],
        [cote.fin + cote.attache * 4 * unite_px, b + depasse],
        [a, b],
    ]
    axe = (b - a) / np.linalg.norm(b - a)
    tiret = (axe + cote.attache) / math.sqrt(2) * 5 * unite_px
    chemins += [[a - tiret, a + tiret], [b - tiret, b + tiret]]
    milieu = (a + b) / 2
    # Le texte se lit le long de la ligne, de l'autre côté que l'avion.
    sx, sy = cam.ecran(axe)
    angle = math.degrees(math.atan2(sy, sx))
    if angle > 90:
        angle -= 180
    elif angle <= -90:
        angle += 180
    ox, oy = cam.ecran(cote.attache)
    norme = math.hypot(ox, oy) or 1
    texte = {
        "pos": [round(float(v), 3) for v in milieu],
        "t": cote.texte,
        "a": round(angle, 1),
        "o": [round(12 * ox / norme, 1), round(-12 * oy / norme, 1)],
    }
    return [{"p": [[round(float(v), 3) for v in q] for q in c]} for c in chemins], texte


# -- Les légendes ----------------------------------------------------------------------


def cotes_des_legendes(reperes: dict[str, list[float]], cam: Camera) -> dict[str, int]:
    """La colonne de chaque repère : -1 à gauche, 1 à droite.

    Les repères les plus à gauche à l'écran vont à gauche, autant que de l'autre
    côté à une près : une colonne chargée croiserait ses lignes de rappel.
    """
    ordre = sorted(reperes, key=lambda nom: cam.ecran(reperes[nom])[0])
    moitie = len(ordre) // 2
    return {nom: -1 if i < moitie else 1 for i, nom in enumerate(ordre)}


def etaler(hauteurs: list[float], ecart: float) -> list[float]:
    """Des hauteurs (de haut en bas) écartées d'au moins `ecart`, au plus près des leurs.

    Les légendes qui se chevauchent forment un groupe, centré sur la moyenne
    de leurs repères ; deux groupes qui se touchent fusionnent.
    """
    groupes: list[list[float]] = []
    for h in hauteurs:
        groupes.append([h])
        while len(groupes) > 1:
            dessus, dessous = groupes[-2], groupes[-1]
            bas = sum(dessus) / len(dessus) - (len(dessus) - 1) * ecart / 2
            haut = sum(dessous) / len(dessous) + (len(dessous) - 1) * ecart / 2
            if bas - haut >= ecart:
                break
            groupes[-2:] = [dessus + dessous]
    etalees = []
    for groupe in groupes:
        sommet = sum(groupe) / len(groupe) + (len(groupe) - 1) * ecart / 2
        etalees += [sommet - i * ecart for i in range(len(groupe))]
    return etalees


def legendes(
    reperes: dict[str, list[float]], cam: Camera, cadre: Cadre, sens_de: dict[str, int]
) -> tuple[list, list, list]:
    """Chaque repère, sa ligne de rappel coudée, et son nom dans sa colonne."""
    px = 2**-cadre.zoom
    colonnes: dict[int, list] = {-1: [], 1: []}
    for nom, p in reperes.items():
        sx, sy = cam.ecran(p)
        colonnes[sens_de[nom]].append((sy, sx, nom, p))
    points, rappels, noms = [], [], []
    for sens, liste in colonnes.items():
        x = cadre.droite if sens > 0 else cadre.gauche
        liste.sort(reverse=True)
        hauteurs = etaler([sy for sy, *_ in liste], ECART_LEGENDES * px)
        for (sy, sx, nom, p), y in zip(liste, hauteurs, strict=True):
            coude = cam.deplacer(p, x - sens * 12 * px - sx, y - sy)
            bout = cam.deplacer(p, x - sx, y - sy)
            points.append({"pos": [round(float(v), 3) for v in p]})
            rappels.append({"p": [[round(float(v), 3) for v in p], coude, bout]})
            noms.append(
                {"pos": bout, "t": nom, "ancre": "start" if sens > 0 else "end", "o": [6 * sens, 0]}
            )
    return points, rappels, noms


# -- La scène --------------------------------------------------------------------------


def calque_traits(data: list, couleur: str, nom: str, largeur: float = 1) -> pdk.Layer:
    return pdk.Layer(
        "PathLayer",
        id=nom,
        data=data,
        get_path="p",
        get_color=list(rgb(couleur)),
        width_units=Litteral("pixels"),
        get_width=largeur,
        # Face à la caméra : couché au sol (le défaut), un trait vu de côté disparaît.
        billboard=True,
        parameters={"depthCompare": "always"},
        pickable=False,
    )


def calque_textes(
    data: list, couleur: str, nom: str, taille: int, ancre: str, cadre: bool
) -> pdk.Layer:
    reglages = {}
    if cadre:
        reglages = {
            "background": True,
            "get_background_color": [*rgb(FOND_ETIQUETTE), 235],
            "get_border_color": [*rgb(couleur), 200],
            "get_border_width": 1,
            "background_padding": [7, 4],
        }
    return pdk.Layer(
        "TextLayer",
        id=nom,
        data=data,
        get_position="pos",
        get_text="t",
        get_color=list(rgb(couleur)),
        get_size=taille,
        get_angle="a || 0",
        get_pixel_offset=f"o || {[0, 0]}",
        get_text_anchor=Litteral(ancre),
        get_alignment_baseline=Litteral("center"),
        font_family=Litteral("Archivo, system-ui, sans-serif"),
        character_set=Litteral("auto"),
        parameters={"depthCompare": "always"},
        pickable=False,
        **reglages,
    )


def scene_plan(code: str, angle: str, ecran: tuple[float, float], legender: bool) -> Carte:
    """L'avion en plan, coté, et légendé si la place le permet."""
    g = gabarits()[code]
    mq = calculer(code, "plan")
    _, elevation, azimut = ANGLES[angle]
    cam = Camera(elevation, azimut)
    coins = boite(g, mq)
    mesures = cotes(g, mq, angle)
    lignes_de_cote = [c.debut + c.attache * c.recul for c in mesures]
    lignes_de_cote += [c.fin + c.attache * c.recul for c in mesures]
    sens_de = cotes_des_legendes(mq.reperes, cam) if legender else {}
    marges = [16.0, 16.0]
    for nom, sens in sens_de.items():
        i = 0 if sens < 0 else 1
        marges[i] = max(marges[i], largeur_texte(nom) + 58)
    cadre = cadrer(np.vstack([coins, *lignes_de_cote]), cam, ecran, (marges[0], marges[1]))
    zoom, px = cadre.zoom, 2**-cadre.zoom
    calques = [
        pdk.Layer(
            "ScenegraphLayer",
            id=f"plan_{code}",
            data=[{"p": [0, 0, 0]}],
            scenegraph=Litteral(modeles.url(code, "plan")),
            get_position="p",
            # Le nez vers l'est (+x), l'aile gauche au nord, le haut en z.
            get_orientation=[0, 90, 90],
            size_scale=1,
            _lighting=Litteral("pbr"),
            pickable=False,
        )
    ]
    lignes, chiffres = [], []
    for cote in mesures:
        chemins, texte = traits_de_cote(cote, cam, px)
        lignes += chemins
        chiffres.append(texte)
    calques.append(calque_traits(lignes, COTE, "cotes"))
    calques.append(calque_textes(chiffres, COTE, "chiffres_cotes", 13, "middle", cadre=False))
    if legender:
        points, rappels, noms = legendes(mq.reperes, cam, cadre, sens_de)
        calques.append(calque_traits(rappels, TRAIT, "rappels"))
        calques.append(
            pdk.Layer(
                "ScatterplotLayer",
                id="reperes",
                data=points,
                get_position="pos",
                get_radius=3,
                radius_units=Litteral("pixels"),
                billboard=True,
                get_fill_color=list(rgb(TRAIT)),
                parameters={"depthCompare": "always"},
            )
        )
        for ancre in ("start", "end"):
            ici = [n for n in noms if n["ancre"] == ancre]
            calques.append(calque_textes(ici, TRAIT, f"noms_{ancre}", 13, ancre, cadre=True))
    vue = pdk.View(type="OrbitView", controller=True, orthographic=True)
    etat = {
        "target": [round(float(v), 2) for v in cadre.cible],
        "rotationX": elevation,
        "rotationOrbit": azimut,
        "zoom": round(zoom, 3),
        "minZoom": round(zoom - 1, 3),
        "maxZoom": round(zoom + 3, 3),
    }
    return Carte(views=[vue], initial_view_state=etat, layers=calques, map_style=None)
