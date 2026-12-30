"""Le ciel en relief : deux scènes en trois dimensions, tirées des relevés de la semaine.

LES ÉTAGES DE CROISIÈRE. Au-dessus de 29 000 pieds, chaque sens de vol a ses
niveaux : impairs dans un demi-cercle de caps, pairs dans l'autre. Aux
États-Unis la frontière est nord-sud (vers l'est en impair) ; la France,
l'Espagne, le Portugal et l'Italie la tracent est-ouest (vers le sud en
impair). Les relevés le montrent sans qu'on le leur dise : vue de côté, une
semaine de croisière se range en couches de couleurs alternées. Mesuré sur
un mois de relevés : 97 % de conformité au-dessus de la France avec la
frontière est-ouest, 53 % seulement avec la frontière nord-sud.

LES COULOIRS D'APPROCHE. Sous 3 000 m autour d'un grand aéroport, une semaine
de relevés dessine les axes d'arrivée, l'éventail des départs et les paliers
d'attente. Le sens d'atterrissage le plus fréquent s'en déduit : il suit le
vent, et décide quelles communes sont survolées à basse altitude.

POURQUOI UNE VUE EN ORBITE PLUTÔT QU'UNE CARTE. deck.gl plafonne
l'inclinaison d'une carte à 60° : des étages distants de 300 m ne s'y
séparent jamais. Une `OrbitView` sur des coordonnées projetées en kilomètres
laisse regarder le bloc de côté. La hauteur y est dilatée, et la légende le
dit.

Rien ne bouge seul : le visiteur choisit l'angle, ou fait tourner la scène.

Sécurité : les requêtes sont du texte fixe. Les bornes de région viennent de
ce module, le code d'aéroport d'une liste tirée de l'entrepôt, et tous
passent en paramètres liés. Les libellés de la scène sont des codes IATA
filtrés et des nombres ; le HTML de la page n'en reçoit aucun.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

from socle.cadre import choix_obligatoire
from socle.entrepot import load, par_version
from socle.texte import nombre
from socle.theme import PALETTE_NUIT, TOKENS_NUIT, is_handheld, rgb
from vues.fond import FOND_URL, Carte

#: Les terres de Natural Earth, celles du fond du radar.
TERRES = Path(__file__).resolve().parents[1] / "static" / "carte" / "terres.geojson"

#: Kilomètres par degré de latitude.
KM_PAR_DEGRE = 111.32

#: Les niveaux de croisière montrés : FL 290 à FL 410, où la règle s'applique
#: par pas de 1 000 pieds (espacement vertical réduit, RVSM).
NIVEAU_BAS, NIVEAU_HAUT = 29, 41

#: Points envoyés au navigateur. Au-delà, la description de la scène dépasse
#: le mégaoctet, pour une image que quelques dizaines de milliers de points
#: remplissent déjà.
POINTS_MAX = {"bureau": 40_000, "poche": 16_000}


@dataclass(frozen=True)
class Region:
    """Une boîte de ciel et la frontière de sa règle des niveaux."""

    sud: float
    nord: float
    ouest: float
    est: float
    #: Les caps de [axe, axe + 180[ volent aux niveaux impairs.
    axe: int
    impair: str
    pair: str
    pays: str
    #: Azimut de la caméra de côté, choisi pour que les deux sens de la règle
    #: aillent vers la gauche et la droite de l'image : vu de face, un flux
    #: qui s'éloigne ne se distingue pas d'un flux qui approche.
    azimut: int
    #: Vu de côté, le flux des niveaux impairs va-t-il vers la droite ?
    impair_a_droite: bool


REGIONS = {
    # Le nord à droite : les avions vers le sud filent à gauche.
    "France": Region(
        42.5, 51.0, -4.8, 8.2, 90, "vers le sud", "vers le nord", "la France", -90, False
    ),
    # L'est à droite.
    "Est des États-Unis": Region(
        33.0, 43.0, -90.0, -72.0, 0, "vers l'est", "vers l'ouest", "l'est des États-Unis", 0, True
    ),
}

#: La croisière stable de la semaine dans une boîte. `round(ft / 1000)` donne
#: le niveau : les altitudes barométriques arrivent par pas de 25 pieds.
ETAGES_SQL = """
select longitude as lon, latitude as lat, barometric_altitude_ft as ft, heading_deg as cap
from marts.fct_aircraft_positions
where not is_on_ground and not is_position_stale
  and barometric_altitude_ft between 28500 and 41500
  and abs(coalesce(vertical_rate_ms, 0)) < 1
  and heading_deg is not null
  and latitude between ? and ? and longitude between ? and ?
  and snapshot_at > (select max(snapshot_at) from marts.fct_aircraft_positions) - interval 7 day
"""

#: Les aéroports où une semaine de relevés dessine le plus d'approches.
AEROPORTS_SQL = """
select a.airport_icao_code as code, any_value(d.iata_code) as iata,
       any_value(d.municipality) as ville, any_value(d.latitude) as lat,
       any_value(d.longitude) as lon, any_value(coalesce(d.elevation_ft, 0)) as altitude_ft,
       sum(a.descending_aircraft) as arrivees
from marts.fct_airport_activity a
join marts.dim_airport d on d.icao_code = a.airport_icao_code
where a.activity_hour > (select max(activity_hour) from marts.fct_airport_activity) - interval 7 day
  and d.airport_type = 'large_airport' and d.iata_code is not null
group by 1
order by arrivees desc
limit 10
"""

#: Les positions basses de la semaine autour d'un aéroport (boîte en degrés).
COULOIRS_SQL = """
select longitude as lon, latitude as lat, barometric_altitude_m as alt,
       heading_deg as cap, flight_phase as phase
from marts.fct_aircraft_positions
where not is_on_ground and not is_position_stale
  and flight_phase in ('montee', 'descente', 'croisiere')
  and barometric_altitude_m is not null and barometric_altitude_m < ?
  and latitude between ? and ? and longitude between ? and ?
  and snapshot_at > (select max(snapshot_at) from marts.fct_aircraft_positions) - interval 7 day
"""

#: Les autres aéroports de ligne dans le champ, pour se repérer.
VOISINS_SQL = """
select iata_code as iata, latitude as lat, longitude as lon
from marts.dim_airport
where airport_type in ('large_airport', 'medium_airport') and has_scheduled_service
  and iata_code is not null
  and latitude between ? and ? and longitude between ? and ?
"""

#: Rayon montré autour d'un aéroport, et plafond au-dessus de son terrain.
RAYON_KM = 45
PLAFOND_M = 3000
#: Dilatation de la hauteur des couloirs : une pente de 3° s'y lit à 12°.
DILATATION_COULOIRS = 4
#: Où se lit le sens d'atterrissage : en descente, à moins de 18 km de la
#: piste et à moins de 900 m au-dessus d'elle, l'avion est aligné.
FINALE_KM, FINALE_M = 18, 900

_IATA = re.compile(r"[A-Z0-9]{3}")

#: Les angles proposés : (élévation, azimut) de la caméra.
ANGLES = {
    # De profil exact : en projection orthographique, chaque étage devient un trait.
    # Presque à l'horizontale : à 3°, 1 000 km de profondeur étalent chaque
    # étage sur la hauteur du suivant ; à 1°, il garde l'épaisseur d'une dalle.
    "cote": ("De côté", 1, 0),
    # L'azimut s'ajoute à celui de la région ; de dessus, le nord est en haut.
    "biais": ("En perspective", 30, -32),
    "dessus": ("De dessus", 90, 0),
}
#: Les étages n'ont pas de perspective : à 30°, la profondeur mêle les treize
#: niveaux en un seul nuage. La scène se fait tourner à la main.
ANGLES_ETAGES = ("cote", "dessus")
#: Largeur d'une altitude écrite (« ← 12 500 m ») ou d'un point cardinal, en pixels.
MARGE_ETIQUETTES = 85


# -- Géométrie ---------------------------------------------------------------


def projeter(lon, lat, lon0: float, lat0: float):
    """Degrés vers kilomètres autour de (lon0, lat0) : assez juste à 500 km près."""
    kx = KM_PAR_DEGRE * math.cos(math.radians(lat0))
    return (lon - lon0) * kx, (lat - lat0) * KM_PAR_DEGRE


def dans_le_demi_cercle(cap, axe: int):
    """Vrai si le cap tombe dans [axe, axe + 180[, le demi-cercle des niveaux impairs."""
    return (cap - axe) % 360 < 180


def direction(cap: float) -> str:
    """« face au nord », « face à l'ouest »... pour un cap en degrés."""
    noms = (
        "au nord",
        "au nord-est",
        "à l'est",
        "au sud-est",
        "au sud",
        "au sud-ouest",
        "à l'ouest",
        "au nord-ouest",
    )
    return "face " + noms[round((cap % 360) / 45) % 8]


@cache
def _terres() -> list[list[list[float]]]:
    """Les anneaux des terres de Natural Earth, lus une fois."""
    chemin = TERRES
    anneaux = []
    for entite in json.loads(chemin.read_text(encoding="utf-8"))["features"]:
        geometrie = entite["geometry"]
        polygones = (
            [geometrie["coordinates"]]
            if geometrie["type"] == "Polygon"
            else geometrie["coordinates"]
        )
        for polygone in polygones:
            anneaux.extend(polygone)
    return anneaux


def cotes(sud: float, nord: float, ouest: float, est: float, lon0: float, lat0: float):
    """Les traits de côte dans la boîte, projetés, à l'altitude zéro."""
    chemins = []
    for anneau in _terres():
        trait = []
        for lon, lat in anneau:
            if sud <= lat <= nord and ouest <= lon <= est:
                x, y = projeter(lon, lat, lon0, lat0)
                trait.append([round(x, 1), round(y, 1), 0])
            elif trait:
                if len(trait) > 1:
                    chemins.append({"p": trait})
                trait = []
        if len(trait) > 1:
            chemins.append({"p": trait})
    return chemins


# -- Données -----------------------------------------------------------------


@par_version
def etages(nom: str, points_max: int) -> tuple[pd.DataFrame, float | None]:
    """Les points de la scène (x, y, z en km, s = demi-cercle impair) et la conformité."""
    region = REGIONS[nom]
    brut = load(ETAGES_SQL, (region.sud, region.nord, region.ouest, region.est))
    if brut.empty:
        return brut, None
    niveau = (brut["ft"] / 1000).round().astype(int)
    impair = dans_le_demi_cercle(brut["cap"], region.axe)
    conformite = float(((niveau % 2 == 1) == impair).mean())
    lon0, lat0 = (region.ouest + region.est) / 2, (region.sud + region.nord) / 2
    x, y = projeter(brut["lon"], brut["lat"], lon0, lat0)
    scene = pd.DataFrame({"x": x, "y": y, "z": (brut["ft"] - 28_500) / 1000, "s": impair})
    if len(scene) > points_max:
        scene = scene.sample(points_max, random_state=0)
    scene["s"] = scene["s"].astype(int)
    return scene.round(1).reset_index(drop=True), conformite


@par_version
def aeroports() -> pd.DataFrame:
    """Les grands aéroports de la semaine, du plus fréquenté au moins."""
    liste = load(AEROPORTS_SQL)
    liste = liste[liste["iata"].fillna("").str.fullmatch(_IATA)]
    ville = liste["ville"].fillna("").str.split(" (", regex=False).str[0].str.strip()
    liste = liste.assign(libelle=(ville + " " + liste["iata"]).str.strip())
    return liste.reset_index(drop=True)


def boite(lat: float, lon: float, rayon_km: float) -> tuple[float, float, float, float]:
    """(sud, nord, ouest, est) d'un carré de `rayon_km` autour d'un point."""
    dlat = rayon_km / KM_PAR_DEGRE
    dlon = rayon_km / (KM_PAR_DEGRE * math.cos(math.radians(lat)))
    return lat - dlat, lat + dlat, lon - dlon, lon + dlon


@par_version
def couloirs(code: str, points_max: int) -> tuple[pd.DataFrame, dict | None]:
    """Les points autour d'un aéroport (x, y, z, p = phase) et son sens d'atterrissage."""
    liste = aeroports()
    ligne = liste[liste["code"] == code]
    if ligne.empty:
        return pd.DataFrame(), None
    a = ligne.iloc[0]
    terrain = float(a["altitude_ft"]) * 0.3048
    sud, nord, ouest, est = boite(a["lat"], a["lon"], RAYON_KM)
    brut = load(COULOIRS_SQL, (terrain + PLAFOND_M, sud, nord, ouest, est))
    if brut.empty:
        return brut, None
    x, y = projeter(brut["lon"], brut["lat"], a["lon"], a["lat"])
    distance = (x**2 + y**2) ** 0.5
    hauteur = (brut["alt"] - terrain).clip(lower=0)
    garde = distance <= RAYON_KM
    finale = garde & (brut["phase"] == "descente") & (distance < FINALE_KM)
    sens = sens_d_atterrissage(brut.loc[finale & (hauteur < FINALE_M), "cap"])
    code_phase = brut["phase"].map({"montee": 0, "descente": 1, "croisiere": 2})
    scene = pd.DataFrame(
        {"x": x, "y": y, "z": hauteur / 1000 * DILATATION_COULOIRS, "p": code_phase}
    )[garde]
    if len(scene) > points_max:
        scene = scene.sample(points_max, random_state=0)
    return scene.round(2).reset_index(drop=True), sens


def sens_d_atterrissage(caps: pd.Series) -> dict | None:
    """Le cap d'atterrissage le plus fréquent, et la part des arrivées alignées dessus.

    Les caps sont regroupés par dizaine de degrés ; une arrivée compte pour
    le sens dominant si elle en est à moins de 30°. Moins de 30 arrivées
    alignées en une semaine : pas assez pour conclure.
    """
    caps = caps.dropna()
    if len(caps) < 30:
        return None
    dizaines = (caps / 10).round().astype(int) % 36 * 10
    dominant = int(dizaines.value_counts().idxmax())
    ecart = ((caps - dominant + 180) % 360 - 180).abs()
    return {"cap": dominant, "part": float((ecart <= 30).mean()), "n": len(caps)}


# -- Scènes ------------------------------------------------------------------

#: Les encres des scènes : celles de la nuit, quel que soit le thème de la
#: page. Une scène 3D se lit comme un écran radar ; sur le bleu pâle du thème
#: clair, ses nuages de points perdaient leur relief.
ENCRES = TOKENS_NUIT
#: Demi-cercle des niveaux impairs, et des pairs : l'ocre et le bleu, que
#: distinguent aussi les daltonismes rouge-vert.
IMPAIR, PAIR = PALETTE_NUIT[2], PALETTE_NUIT[1]
#: Les phases dans les couleurs du radar, en version nuit.
PHASES = {"descente": PALETTE_NUIT[2], "montee": PALETTE_NUIT[1], "croisiere": PALETTE_NUIT[0]}


def _couleur(teinte: str) -> list[int]:
    return list(rgb(teinte))


def orientation(angle: str, base: int = 0) -> tuple[int, int]:
    """(élévation, azimut) de la caméra pour cet angle, autour d'un azimut de base."""
    _, elevation, azimut = ANGLES[angle]
    return (elevation, 0) if angle == "dessus" else (elevation, base + azimut)


def cadrage(
    angle: str, boite_km: tuple[float, float, float], ecran: tuple[float, float], base: int = 0
) -> float:
    """Le zoom qui fait tenir une boîte (largeur, profondeur, hauteur) à l'écran.

    Son emprise est calculée telle que la voit une caméra orthographique,
    tournée de l'azimut puis inclinée de l'élévation de l'angle choisi ; une
    perspective en reste proche au centre de l'image.
    """
    elevation, azimut = orientation(angle, base)
    e, a = math.radians(elevation), math.radians(azimut)
    largeur, profondeur, hauteur = boite_km
    vu_x = largeur * abs(math.cos(a)) + profondeur * abs(math.sin(a))
    au_sol_y = largeur * abs(math.sin(a)) + profondeur * abs(math.cos(a))
    vu_y = au_sol_y * math.sin(e) + hauteur * math.cos(e)
    largeur_px, hauteur_px = ecran
    return math.log2(min(largeur_px / (vu_x * 1.12), hauteur_px / (vu_y * 1.12)))


def a_l_ecran(x: float, y: float, azimut: float) -> float:
    """Abscisse à l'écran d'un point du sol, pour une caméra tournée de cet azimut."""
    a = math.radians(azimut)
    return x * math.cos(a) - y * math.sin(a)


def au_loin(x: float, y: float, azimut: float) -> float:
    """Profondeur d'un point du sol : positive derrière le centre de la scène."""
    a = math.radians(azimut)
    return x * math.sin(a) + y * math.cos(a)


def coin_a_droite(angle: str, demi_x: float, demi_y: float, base: int = 0) -> tuple[float, float]:
    """Le coin de la boîte qui tombe le plus à droite de l'image, sous cet angle.

    Les niveaux s'y écrivent : posés sur un autre coin, ils tombaient au
    milieu du nuage dès que la caméra tournait.
    """
    azimut = orientation(angle, base)[1]
    coins = [(sx * demi_x, sy * demi_y) for sx in (-1, 1) for sy in (-1, 1)]
    return max(coins, key=lambda c: (round(a_l_ecran(*c, azimut), 6), -c[1], -c[0]))


def _vue(angle: str, zoom: float, cible_z: float, orthographique: bool, base: int = 0) -> tuple:
    elevation, azimut = orientation(angle, base)
    vue = pdk.View(type="OrbitView", controller=True, orthographic=orthographique)
    etat = {
        "target": [0, 0, round(cible_z, 1)],
        "rotationX": elevation,
        "rotationOrbit": azimut,
        "zoom": round(zoom, 3),
        "minZoom": round(zoom - 1.5, 3),
        "maxZoom": round(zoom + 3, 3),
    }
    return vue, etat


def _trait(chemins: list, teinte: str) -> pdk.Layer:
    return pdk.Layer(
        "PathLayer",
        data=chemins,
        get_path="p",
        get_color=_couleur(teinte),
        width_min_pixels=1,
        get_width=0,
        pickable=False,
    )


def altitude_m(niveau: int) -> str:
    """« 10 700 m » pour le niveau 35 (35 000 pieds), à la centaine près."""
    # Espaces insécables : un nombre ne se coupe pas en fin de ligne.
    return f"{round(niveau * 1000 * 0.3048, -2):,.0f}\u00a0m".replace(",", "\u00a0")


def _texte(data: list, taille: int, ancre: str = "start", nom: str = "textes") -> pdk.Layer:
    return pdk.Layer(
        "TextLayer",
        id=nom,
        data=data,
        get_position="pos",
        get_text="t",
        get_color="c",
        get_size=taille,
        # Un écart en pixels, s'il y en a un : il reste le même à tout zoom.
        get_pixel_offset=f"o || {[0, 0]}",
        get_text_anchor=f'"{ancre}"',
        get_alignment_baseline='"center"',
        # Entre guillemets : pydeck lit toute chaîne qui en contient comme
        # une expression, et une liste de polices nue n'en est pas une.
        font_family='"Archivo, system-ui, sans-serif"',
        background=True,
        get_background_color=[*_couleur(ENCRES["eau"]), 210],
        background_padding=[4, 2],
        # Le jeu de caractères déduit des textes : celui par défaut, ASCII,
        # n'a ni flèches ni accents. Entre guillemets, pour la même raison.
        character_set='"auto"',
        # Par-dessus les points : une étiquette cachée par un nuage n'aide personne.
        parameters={"depthCompare": "always"},
        pickable=False,
    )


def scene_etages(nom: str, scene: pd.DataFrame, angle: str, ecran: tuple[float, float]) -> Carte:
    """Le bloc des étages : une couche par niveau, colorée par demi-cercle de caps."""
    region = REGIONS[nom]
    lon0, lat0 = (region.ouest + region.est) / 2, (region.sud + region.nord) / 2
    demi_x, demi_y = projeter(region.est, region.nord, lon0, lat0)
    # Un étage de 1 000 pieds, dilaté ; deux fois plus sur un écran étroit,
    # plus haut que large, où treize altitudes écrites doivent tenir.
    pas = max(demi_x, demi_y) / (10 if ecran[0] >= 600 else 5)
    impair, pair = _couleur(IMPAIR), _couleur(PAIR)
    haut = (NIVEAU_HAUT - NIVEAU_BAS + 1) * pas
    coins = [[-demi_x, -demi_y], [demi_x, -demi_y], [demi_x, demi_y], [-demi_x, demi_y]]
    cadre = [{"p": [[*c, 0] for c in [*coins, coins[0]]]}]
    aretes = [{"p": [[*c, 0], [*c, haut]]} for c in coins]
    calques = [
        _trait(
            cotes(region.sud, region.nord, region.ouest, region.est, lon0, lat0), ENCRES["cote"]
        ),
        _trait(cadre, ENCRES["line_strong"]),
        _trait(aretes, ENCRES["line"]),
        pdk.Layer(
            "PointCloudLayer",
            data=scene.assign(z=scene["z"] * pas),
            get_position=["x", "y", "z"],
            get_color=f"s ? {impair} : {pair}",
            point_size=1.6,
            pickable=False,
        ),
    ]
    azimut = orientation(angle, region.azimut)[1]
    muet = _couleur(ENCRES["muted"])
    a = math.radians(azimut)
    if angle == "dessus":
        # Chaque point cardinal posé au milieu d'un bord, écarté de quelques pixels.
        cardinaux = [
            ("Est", demi_x, 0, 1, 0),
            ("Ouest", -demi_x, 0, -1, 0),
            ("Nord", 0, demi_y, 0, -1),
            ("Sud", 0, -demi_y, 0, 1),
        ]
    else:
        # De côté, sous les deux bouts du sol ; ceux qui tomberaient au milieu
        # de l'image, ou derrière le nuage, se taisent.
        cardinaux = [
            (nom_, x, y, math.copysign(1, a_l_ecran(x, y, azimut)), 1)
            for nom_, x, y in (
                ("Est", demi_x, 0),
                ("Ouest", -demi_x, 0),
                ("Nord", 0, demi_y),
                ("Sud", 0, -demi_y),
            )
            if abs(a_l_ecran(x, y, azimut)) > 0.5 * max(demi_x, demi_y)
            and au_loin(x, y, azimut) < 1e-6
        ]
    calques.append(
        _texte(
            [
                {
                    "t": nom_,
                    "pos": [round(x, 1), round(y, 1), 0],
                    "c": muet,
                    "o": [round(sx * (4 * len(nom_) + 10)), sy * 14],
                }
                for nom_, x, y, sx, sy in cardinaux
            ],
            13,
            "middle",
            "cardinaux",
        )
    )
    centre = [0.0, 0.0]
    marge = MARGE_ETIQUETTES / 2
    # Vus de dessus, les treize niveaux tomberaient au même point.
    if angle != "dessus":
        marge = MARGE_ETIQUETTES
        x, y = coin_a_droite(angle, demi_x, demi_y, region.azimut)
        droite = {True: "→", False: "←"}
        niveaux = [
            {
                # La flèche dit le sens de vol de l'étage, tel qu'on le voit de côté.
                "t": f"{droite[(n % 2 == 1) == region.impair_a_droite]} {altitude_m(n)}",
                "pos": [round(x, 1), round(y, 1), round((n - 28.5) * pas, 1)],
                "c": impair if n % 2 else pair,
                "o": [10, 0],
            }
            for n in range(NIVEAU_BAS, NIVEAU_HAUT + 1)
        ]
        calques.append(_texte(niveaux, 12, nom="niveaux"))
    # Les étiquettes gardent leur taille en pixels : leur place se réserve en
    # pixels, sinon elles débordent d'un écran de téléphone.
    reste = (ecran[0] - 2 * marge, ecran[1])
    zoom = cadrage(angle, (2 * demi_x, 2 * demi_y, haut), reste, region.azimut)
    if angle != "dessus":
        # Le bloc et ses altitudes, ensemble, au milieu de l'image.
        km = (MARGE_ETIQUETTES / 2) / 2**zoom
        centre = [round(km * math.cos(a), 1), round(-km * math.sin(a), 1)]
    vue, etat = _vue(angle, zoom, haut / 2, True, region.azimut)
    etat["target"][:2] = centre
    return Carte(
        views=[vue], initial_view_state=etat, layers=calques, map_style=f"{FOND_URL}/style.json"
    )


def scene_couloirs(code: str, scene: pd.DataFrame, angle: str, ecran: tuple[float, float]) -> Carte:
    """L'entonnoir d'un aéroport : départs, arrivées et paliers, sous 3 000 m."""
    liste = aeroports()
    a = liste[liste["code"] == code].iloc[0]
    sud, nord, ouest, est = boite(a["lat"], a["lon"], RAYON_KM * 1.2)
    montee, descente, palier = (_couleur(PHASES[p]) for p in ("montee", "descente", "croisiere"))
    muet, texte = _couleur(ENCRES["muted"]), _couleur(ENCRES["text"])
    anneaux, reperes = [], []
    for rayon in (10, 20, 40):
        cercle = [
            [
                round(rayon * math.cos(math.radians(d)), 2),
                round(rayon * math.sin(math.radians(d)), 2),
                0,
            ]
            for d in range(0, 361, 6)
        ]
        anneaux.append({"p": cercle})
        # De côté, les distances s'empileraient sur l'aéroport.
        if angle != "cote":
            reperes.append({"t": f"{rayon} km", "pos": [0, -rayon, 0], "c": muet})
    voisins = load(VOISINS_SQL, (sud, nord, ouest, est))
    for v in voisins.itertuples():
        if isinstance(v.iata, str) and _IATA.fullmatch(v.iata):
            x, y = projeter(v.lon, v.lat, a["lon"], a["lat"])
            if (x**2 + y**2) ** 0.5 <= RAYON_KM * 1.1:
                reperes.append({"t": v.iata, "pos": [round(x, 2), round(y, 2), 0], "c": texte})
    hauteur = PLAFOND_M / 1000 * DILATATION_COULOIRS
    # Cadré sur le cœur de l'entonnoir : l'anneau des 40 km peut déborder.
    zoom = cadrage(angle, (1.6 * RAYON_KM, 1.6 * RAYON_KM, hauteur), ecran)
    # La perspective donne sa profondeur à l'entonnoir ; de côté ou de dessus,
    # elle grossirait seulement ce qui est près de la caméra.
    vue, etat = _vue(angle, zoom, hauteur / 3, angle != "biais")
    return Carte(
        views=[vue],
        initial_view_state=etat,
        layers=[
            _trait(cotes(sud, nord, ouest, est, a["lon"], a["lat"]), ENCRES["cote"]),
            _trait(anneaux, ENCRES["line_strong"]),
            pdk.Layer(
                "PointCloudLayer",
                data=scene,
                get_position=["x", "y", "z"],
                get_color=f"p == 0 ? {montee} : (p == 1 ? {descente} : {palier})",
                point_size=2,
                pickable=False,
            ),
            _texte(reperes, 13, "middle", "reperes"),
        ],
        map_style=f"{FOND_URL}/style.json",
    )


# -- Sections ----------------------------------------------------------------


def _ecran() -> tuple[float, float]:
    """Taille supposée de la scène, en pixels, selon l'appareil."""
    return (350, 320) if is_handheld() else (1180, 560)


def _cles(entrees: list[tuple[str, str]]) -> str:
    """La légende des couleurs. Les libellés sont du texte de ce module."""
    return (
        '<p class="cles-relief">'
        + "".join(
            f'<span><i style="background:{teinte}"></i>{texte}</span>' for teinte, texte in entrees
        )
        + "</p>"
    )


def _altitudes(niveaux: range) -> str:
    return ", ".join(altitude_m(n).removesuffix("\u00a0m") for n in niveaux) + "\u00a0m"


def render_etages() -> None:
    """Chaque sens de vol a ses étages : la règle des niveaux, vue de côté."""
    ecran = _ecran()
    nom = st.session_state.get("relief_region")
    nom = nom if nom in REGIONS else next(iter(REGIONS))
    poche = "poche" if is_handheld() else "bureau"
    scene, conformite = etages(nom, POINTS_MAX[poche])
    region = REGIONS[nom]
    part = f"{round(100 * conformite)} % des" if conformite is not None else "les"
    partage = (
        "en France, il oppose le sud au nord ; aux États-Unis, l'est à l'ouest"
        if region.axe == 90
        else "aux États-Unis, il oppose l'est à l'ouest ; en France, le sud au nord"
    )
    st.html(
        "<section><h2>Le ciel est rangé en étages à sens unique</h2>"
        f'<p class="doux">Au-dessus de {region.pays}, {part} avions en croisière cette semaine '
        f"volaient à une altitude réservée à leur sens : {region.impair} à "
        f"{_altitudes(range(31, 36, 2))}…, {region.pair} à {_altitudes(range(32, 37, 2))}… "
        "Deux avions qui se croisent ont ainsi toujours au moins 300\u00a0m d'écart. Chaque pays "
        f"choisit son partage : {partage}.</p></section>"
    )
    gauche, droite = st.columns(2)
    with gauche:
        choix_obligatoire("Région", {n: n for n in REGIONS}, key="relief_region")
    with droite:
        angle = choix_obligatoire(
            "Angle", {k: ANGLES[k][0] for k in ANGLES_ETAGES}, key="relief_angle_etages"
        )
    if scene.empty:
        st.info("Pas encore de croisière relevée dans cette région cette semaine.")
        return
    # La légende avant la scène : on sait ce que disent les couleurs avant de regarder.
    st.html(
        _cles(
            [
                (IMPAIR, f"Avions {region.impair}"),
                (PAIR, f"Avions {region.pair}"),
            ]
        )
    )
    with st.container(key="relief_scene_etages"):
        st.pydeck_chart(
            scene_etages(nom, scene, angle, ecran), height=int(ecran[1]), key=f"relief_etages_{nom}"
        )
    st.html(
        '<p class="doux petit">Chaque point est un avion relevé dans la semaine, chaque bande '
        "une altitude ; la flèche donne le sens de vol de la bande, vu de côté. La hauteur est "
        "dilatée pour séparer des étages distants de 300 m. Faites glisser pour tourner autour "
        "du bloc ; vu de dessus, chaque couleur dessine ses routes. "
        f"{nombre(len(scene))} positions tirées au hasard.</p>"
    )


def render_couloirs() -> None:
    """Les couloirs d'approche d'un grand aéroport, et son sens d'atterrissage."""
    liste = aeroports()
    if liste.empty:
        return
    ecran = _ecran()
    options = dict(zip(liste["code"], liste["libelle"], strict=True))
    code = st.session_state.get("relief_aeroport")
    if code not in options:
        code = "LFPG" if "LFPG" in options else next(iter(options))
        st.session_state["relief_aeroport"] = code
    poche = "poche" if is_handheld() else "bureau"
    scene, sens = couloirs(code, POINTS_MAX[poche])
    libelle = options[code]
    if sens and sens["part"] >= 0.6:
        titre = (
            f"À {libelle}, {round(100 * sens['part'])} % des atterrissages se faisaient "
            f"{direction(sens['cap'])}"
        )
    elif sens:
        titre = (
            f"À {libelle}, pas de sens dominant : le plus fréquent, {direction(sens['cap'])}, "
            f"pour {round(100 * sens['part'])} % des atterrissages"
        )
    else:
        titre = f"Les couloirs d'approche de {libelle}"
    st.html(
        f"<section><h2>{titre}</h2>"
        '<p class="doux">Une semaine de relevés sous 3 000 m, dans un rayon de 45 km. Les '
        "arrivées s'alignent sur les pistes bien avant le terrain ; les départs s'ouvrent en "
        "éventail. Les avions décollent et atterrissent face au vent : son sens décide quelles "
        "communes sont survolées à basse altitude.</p></section>"
    )
    gauche, droite = st.columns(2)
    with gauche:
        st.selectbox("Aéroport", list(options), format_func=options.get, key="relief_aeroport")
    with droite:
        # En perspective d'abord : l'entonnoir s'y lit mieux qu'à ras du sol.
        ordre = ("biais", "cote", "dessus")
        angle = choix_obligatoire(
            "Angle", {k: ANGLES[k][0] for k in ordre}, key="relief_angle_couloirs"
        )
    if scene.empty:
        st.info("Pas encore de positions basses relevées autour de cet aéroport cette semaine.")
        return
    with st.container(key="relief_scene_couloirs"):
        st.pydeck_chart(
            scene_couloirs(code, scene, angle, ecran),
            height=int(ecran[1]),
            key=f"relief_couloirs_{code}",
        )
    st.html(
        _cles(
            [
                (PHASES["descente"], "En descente"),
                (PHASES["montee"], "En montée"),
                (PHASES["croisiere"], "En palier (attente, guidage)"),
            ]
        )
        + f'<p class="doux petit">{nombre(len(scene))} positions. La hauteur est dilatée quatre '
        "fois : la pente de 3° d'une approche s'y lit à 12°. Les codes sont ceux des "
        "aéroports voisins.</p>"
    )
