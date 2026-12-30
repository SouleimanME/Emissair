"""Le ciel en relief : de vrais avions en trois dimensions.

Ce module porte ce que partagent les deux scènes de la page, et la scène des
étages ; celle de l'approche est dans `vues.approche`.

LES AVIONS. Chaque avion en vol est dessiné par la maquette de son type,
construite par l'atelier (`atelier/`, servie par `vues.modeles`), à sa
position, son altitude, son cap et sa pente. Ils viennent du direct quand il répond, sinon du relevé le plus chargé
des dernières 24 heures.

LES ÉTAGES DE CROISIÈRE. Au-dessus de 29 000 pieds, chaque sens de vol a ses
niveaux : impairs dans un demi-cercle de caps, pairs dans l'autre. Aux
États-Unis la frontière est nord-sud (vers l'est en impair) ; la France,
l'Espagne, le Portugal et l'Italie la tracent est-ouest (vers le sud en
impair). Vue de côté, les avions en vol se rangent par étages, chacun tourné
dans le sens de son étage ; la semaine de positions dessine les couches en
fond. Mesuré sur un mois : 97 % de conformité au-dessus de la France avec la
frontière est-ouest, 53 % seulement avec la frontière nord-sud.

POURQUOI UNE VUE EN ORBITE PLUTÔT QU'UNE CARTE. deck.gl plafonne
l'inclinaison d'une carte à 60° : on ne regarde jamais une pente de côté.
Une `OrbitView` sur des coordonnées projetées en kilomètres le permet. Les
hauteurs y sont dilatées et les avions grossis, et la légende le dit.

Rien ne bouge seul : le visiteur choisit l'angle, ou fait tourner la scène.

Sécurité : les requêtes sont du texte fixe, toutes les valeurs passent en
paramètres liés. Les étiquettes de la scène sont des nombres et des points
cardinaux. L'infobulle est un gabarit fixe où l'interface insère les valeurs
telles quelles : elle ne reçoit que des indicatifs filtrés ([A-Z0-9]), des
modèles débarrassés des caractères du HTML et des mesures.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
import pydeck as pdk
import streamlit as st
from pydeck.types import String as Litteral

from socle.cadre import choix_obligatoire
from socle.entrepot import load, par_version
from socle.texte import nombre, pluriel
from socle.theme import PALETTE_NUIT, TOKENS_NUIT, is_handheld, rgb
from vues import modeles, radar
from vues.fond import FOND_URL, Carte

#: Les terres de Natural Earth, celles du fond du radar.
TERRES = Path(__file__).resolve().parents[1] / "static" / "carte" / "terres.geojson"

#: Kilomètres par degré de latitude.
KM_PAR_DEGRE = 111.32

#: Les niveaux de croisière montrés : FL 290 à FL 410, où la règle s'applique
#: par pas de 1 000 pieds (espacement vertical réduit, RVSM).
NIVEAU_BAS, NIVEAU_HAUT = 29, 41

#: Positions de la semaine envoyées au navigateur, en fond des étages : assez
#: pour dessiner les couches, sans alourdir la description de la scène.
POINTS_MAX = {"bureau": 20_000, "poche": 8_000}

#: Longueur de l'A320, en mètres : les maquettes sont à l'échelle 1, et un
#: A320 garde la même taille à l'écran ; un A380 y paraît deux fois plus long.
LONGUEUR_REFERENCE_M = 37.6
#: Le type OACI de chaque avion connu, et sa catégorie.
TYPES = Path(__file__).resolve().parents[2] / "dbt" / "emissair" / "seeds" / "types_avions.csv"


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

#: L'heure la plus chargée des dernières 24 heures dans une boîte. Le dernier
#: relevé peut tomber en pleine nuit, quand trois avions tournent autour d'un
#: aéroport : la scène montre plutôt l'heure de pointe, et le dit.
POINTE_SQL = """
select max(snapshot_at) as instant
from marts.fct_aircraft_positions
where not is_on_ground and not is_position_stale
  and latitude between ? and ? and longitude between ? and ?
  and snapshot_at > (select max(snapshot_at) from marts.fct_aircraft_positions) - interval 24 hour
group by date_trunc('hour', snapshot_at)
order by count(distinct aircraft_icao24) desc, instant desc
limit 1
"""

#: Les avions en vol à un relevé, dans une boîte : la dernière position de
#: chacun dans les dix minutes qui le précèdent (les régions de collecte ne
#: relèvent pas à la même minute).
MAINTENANT_SQL = """
select p.aircraft_icao24 as icao, p.callsign, p.longitude as lon, p.latitude as lat,
       p.barometric_altitude_m as alt, p.heading_deg as cap, p.vertical_rate_ms as vz,
       p.ground_speed_kmh as vitesse, p.flight_phase as phase, p.snapshot_at as instant,
       a.aircraft_type as type, a.model as modele
from marts.fct_aircraft_positions p
left join marts.dim_aircraft a on a.aircraft_icao24 = p.aircraft_icao24
where not p.is_on_ground and not p.is_position_stale
  and p.barometric_altitude_m is not null and p.heading_deg is not null
  and p.latitude between ? and ? and p.longitude between ? and ?
  and p.snapshot_at > ? - interval 10 minute and p.snapshot_at <= ?
qualify row_number() over (partition by p.aircraft_icao24 order by p.snapshot_at desc) = 1
"""

#: Le type et le modèle des avions lus en direct.
APPAREILS_SQL = """
select aircraft_icao24 as icao, aircraft_type as type, model as modele
from marts.dim_aircraft
where aircraft_icao24 in (select unnest(?::varchar[]))
"""
#: Attente maximale du direct : au-delà, le dernier relevé.
ATTENTE_DIRECT_S = 2.5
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


@cache
def categories() -> dict[str, str]:
    """Type OACI -> catégorie (monocouloir, gros porteur...), d'après le référentiel dbt."""
    if not TYPES.is_file():
        return {}
    table = pd.read_csv(TYPES, usecols=["type", "categorie"])
    return dict(zip(table["type"], table["categorie"], strict=True))


def maintenant(sud: float, nord: float, ouest: float, est: float) -> tuple[pd.DataFrame, str]:
    """Les avions en vol dans la boîte, et de quand ils datent.

    Le direct s'il répond à temps, sinon le dernier relevé de l'entrepôt.
    Colonnes : icao, callsign, lon, lat, alt (m), cap, vz (m/s), vitesse
    (km/h), phase, type, modele.
    """
    direct = radar.lire_le_direct(ATTENTE_DIRECT_S)
    if direct is not None and direct.positions is not None:
        p = direct.positions
        p = p[
            p["latitude"].between(sud, nord)
            & p["longitude"].between(ouest, est)
            & (p["flight_phase"] != "sol")
            & p["barometric_altitude_ft"].notna()
            & p["heading_deg"].notna()
        ]
        avions = pd.DataFrame(
            {
                "icao": p["aircraft_icao24"],
                "callsign": p["callsign"],
                "lon": p["longitude"],
                "lat": p["latitude"],
                "alt": p["barometric_altitude_ft"] / 3.28084,
                "cap": p["heading_deg"],
                "vz": p.get("vertical_rate_ms", np.nan),
                "vitesse": p["ground_speed_kt"] * 1.852,
                "phase": p["flight_phase"],
            }
        )
        if not avions.empty:
            appareils = load(APPAREILS_SQL, (avions["icao"].tolist(),))
            avions = avions.merge(appareils, on="icao", how="left")
        return avions, f"en direct, à {_heure(direct.lu_le)}"
    pointe = load(POINTE_SQL, (sud, nord, ouest, est))
    if pointe.empty:
        return pd.DataFrame(), "au dernier relevé"
    instant = pointe["instant"].iloc[0]
    avions = load(MAINTENANT_SQL, (sud, nord, ouest, est, instant, instant))
    if avions.empty:
        return avions, "au dernier relevé"
    instant = pd.Timestamp(avions["instant"].max()).tz_convert("UTC")
    return avions.drop(columns="instant"), (
        f"au relevé de {_heure(instant)}, le plus chargé des dernières 24\u00a0heures"
    )


def _heure(instant) -> str:
    """« 14 h 05 UTC », espaces insécables."""
    return instant.strftime("%H\u00a0h\u00a0%M\u00a0UTC")


_INDICATIF = re.compile(r"[A-Z0-9]{2,8}")
#: Libellés des phases dans l'infobulle.
LIBELLES_PHASES = {"descente": "en descente", "montee": "en montée", "croisiere": "en palier"}
NOMS_GABARITS = {
    "monocouloir": "Monocouloir",
    "gros_porteur": "Gros porteur",
    "jet_regional": "Jet régional",
    "turbopropulseur": "Turbopropulseur",
}


def preparer(avions: pd.DataFrame, lon0: float, lat0: float) -> pd.DataFrame:
    """Les avions prêts à dessiner : x, y en km, pente, maquette, textes de l'infobulle."""
    x, y = projeter(avions["lon"], avions["lat"], lon0, lat0)
    vitesse_ms = (avions["vitesse"] / 3.6).clip(lower=30)
    pente = np.degrees(np.arctan2(avions["vz"].fillna(0), vitesse_ms)).clip(-12, 15)
    gabarit = avions["type"].map(categories()) if "type" in avions else None
    indicatif = avions["callsign"].fillna("").str.strip().str.upper()
    indicatif = indicatif.where(indicatif.str.fullmatch(_INDICATIF), avions["icao"].str.upper())
    gabarit = gabarit if gabarit is not None else pd.Series(index=avions.index, dtype=object)
    code = avions["type"] if "type" in avions else pd.Series(None, avions.index, dtype=object)
    # None plutôt que NaN : deux NaN ne sont pas égaux, et rateraient le dictionnaire.
    code, gabarit = (s.astype(object).where(s.notna(), None) for s in (code, gabarit))
    paires = list(zip(code, gabarit, strict=True))
    choisis = {p: modeles.modele_du_relief(*p) for p in set(paires)}
    # L'infobulle insère les valeurs dans son HTML telles quelles : un modèle
    # mal saisi doit rester du texte, d'où le retrait des caractères du HTML.
    modele = (
        avions["modele"].fillna("").astype(str)
        if "modele" in avions
        else pd.Series("", avions.index)
    )
    modele = modele.str.replace(r"[<>&\"']", "", regex=True).str.strip().str.slice(0, 40)
    detail = modele.where(modele != "", gabarit.map(NOMS_GABARITS).fillna("Type inconnu"))
    mesures = [
        f"{nombre(round(a, -1))} m, {nombre(round(v))} km/h, {LIBELLES_PHASES.get(ph, 'en vol')}"
        for a, v, ph in zip(
            avions["alt"], avions["vitesse"].fillna(0), avions["phase"], strict=True
        )
    ]
    return pd.DataFrame(
        {
            "x": np.round(x, 3),
            "y": np.round(y, 3),
            "alt": avions["alt"].to_numpy(),
            "cap": avions["cap"].round(1).to_numpy(),
            "pente": pente.round(1).to_numpy(),
            "m": [choisis[p] for p in paires],
            "p": avions["phase"].map({"montee": 0, "descente": 1}).fillna(2).astype(int).to_numpy(),
            "vol": indicatif.to_numpy(),
            "detail": detail.to_numpy(),
            "mesures": mesures,
        }
    )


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


def teinte_rgb(teinte: str) -> list[int]:
    return list(rgb(teinte))


def orientation(angle: str, base: float = 0, angles: dict | None = None) -> tuple[float, float]:
    """(élévation, azimut) de la caméra pour cet angle, autour d'un azimut de base."""
    _, elevation, azimut = (angles or ANGLES)[angle]
    return (elevation, 0) if angle == "dessus" else (elevation, base + azimut)


def cadrage(
    angle: str,
    boite_km: tuple[float, float, float],
    ecran: tuple[float, float],
    base: float = 0,
    angles: dict | None = None,
) -> float:
    """Le zoom qui fait tenir une boîte (largeur, profondeur, hauteur) à l'écran.

    Son emprise est calculée telle que la voit une caméra orthographique,
    tournée de l'azimut puis inclinée de l'élévation de l'angle choisi ; une
    perspective en reste proche au centre de l'image.
    """
    elevation, azimut = orientation(angle, base, angles)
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


def vue_orbite(
    angle: str,
    zoom: float,
    cible_z: float,
    orthographique: bool,
    base: float = 0,
    angles: dict | None = None,
) -> tuple:
    elevation, azimut = orientation(angle, base, angles)
    vue = pdk.View(type="OrbitView", controller=True, orthographic=orthographique)
    etat = {
        "target": [0, 0, round(cible_z, 1)],
        "rotationX": elevation,
        "rotationOrbit": round(azimut, 1),
        "zoom": round(zoom, 3),
        "minZoom": round(zoom - 1.5, 3),
        "maxZoom": round(zoom + 3, 3),
    }
    return vue, etat


def traits(chemins: list, teinte: str) -> pdk.Layer:
    return pdk.Layer(
        "PathLayer",
        data=chemins,
        get_path="p",
        get_color=teinte_rgb(teinte),
        width_min_pixels=1,
        get_width=0,
        pickable=False,
    )


def altitude_m(niveau: int) -> str:
    """« 10 700 m » pour le niveau 35 (35 000 pieds), à la centaine près."""
    # Espaces insécables : un nombre ne se coupe pas en fin de ligne.
    return f"{round(niveau * 1000 * 0.3048, -2):,.0f}\u00a0m".replace(",", "\u00a0")


def etiquettes(data: list, taille: int, ancre: str = "start", nom: str = "textes") -> pdk.Layer:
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
        get_background_color=[*teinte_rgb(ENCRES["eau"]), 210],
        background_padding=[4, 2],
        # Le jeu de caractères déduit des textes : celui par défaut, ASCII,
        # n'a ni flèches ni accents. Entre guillemets, pour la même raison.
        character_set='"auto"',
        # Par-dessus les points : une étiquette cachée par un nuage n'aide personne.
        parameters={"depthCompare": "always"},
        pickable=False,
    )


def maquettes(avions: pd.DataFrame, taille: float, couleur: str) -> list[pdk.Layer]:
    """Un calque par type d'avion, chacun avec sa maquette de l'atelier.

    `taille` : longueur de l'A320 en unités de la scène ; `couleur` : une
    expression deck.gl sur les colonnes des avions. Le cap et la pente sont
    ceux de chaque avion : la maquette glTF a le haut sur Y, d'où le quart de
    tour du troisième angle, que la pente corrige.
    """
    modeles.chauffer()
    calques = []
    for code, part in avions.groupby("m", sort=True):
        calques.append(
            pdk.Layer(
                "ScenegraphLayer",
                id=f"avions_{code}",
                data=part.drop(columns=["m", "alt"], errors="ignore"),
                scenegraph=Litteral(modeles.url(code, "maquette")),
                get_position=["x", "y", "z"],
                get_orientation="[0, 180 - cap, 90 - pente]",
                get_color=couleur,
                size_scale=taille / LONGUEUR_REFERENCE_M,
                _lighting=Litteral("pbr"),
                pickable=True,
            )
        )
    return calques


def infobulle() -> dict:
    """L'infobulle des avions : un gabarit fixe, trois champs de texte de `preparer`."""
    return {
        "html": "<b>{vol}</b><br/>{detail}<br/>{mesures}",
        "style": {
            "backgroundColor": ENCRES["raised"],
            "color": ENCRES["text"],
            "fontFamily": "Archivo, sans-serif",
            "fontSize": "13px",
            "border": f"1px solid {ENCRES['line_strong']}",
            "borderRadius": "3px",
        },
    }


def scene_etages(
    nom: str,
    scene: pd.DataFrame,
    angle: str,
    ecran: tuple[float, float],
    avions: pd.DataFrame | None = None,
) -> Carte:
    """Le bloc des étages : les avions en vol, sur les couches de la semaine.

    `scene` : les positions de la semaine (x, y, z, s) ; `avions` : ceux en vol
    maintenant, préparés par `preparer`, l'altitude en mètres.
    """
    region = REGIONS[nom]
    lon0, lat0 = (region.ouest + region.est) / 2, (region.sud + region.nord) / 2
    demi_x, demi_y = projeter(region.est, region.nord, lon0, lat0)
    # Un étage de 1 000 pieds, dilaté ; deux fois plus sur un écran étroit,
    # plus haut que large, où treize altitudes écrites doivent tenir.
    pas = max(demi_x, demi_y) / (10 if ecran[0] >= 600 else 5)
    impair, pair = teinte_rgb(IMPAIR), teinte_rgb(PAIR)
    haut = (NIVEAU_HAUT - NIVEAU_BAS + 1) * pas
    coins = [[-demi_x, -demi_y], [demi_x, -demi_y], [demi_x, demi_y], [-demi_x, demi_y]]
    cadre = [{"p": [[*c, 0] for c in [*coins, coins[0]]]}]
    aretes = [{"p": [[*c, 0], [*c, haut]]} for c in coins]
    calques = [
        traits(
            cotes(region.sud, region.nord, region.ouest, region.est, lon0, lat0), ENCRES["cote"]
        ),
        traits(cadre, ENCRES["line_strong"]),
        traits(aretes, ENCRES["line"]),
        # La semaine en fond, pâle : elle dessine les couches, les avions les habitent.
        pdk.Layer(
            "PointCloudLayer",
            data=scene.assign(z=scene["z"] * pas),
            get_position=["x", "y", "z"],
            get_color=f"s ? {[*impair, 55]} : {[*pair, 55]}",
            point_size=1.2,
            pickable=False,
        ),
    ]
    azimut = orientation(angle, region.azimut)[1]
    muet = teinte_rgb(ENCRES["muted"])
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
        etiquettes(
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
        calques.append(etiquettes(niveaux, 12, nom="niveaux"))
    # Les étiquettes gardent leur taille en pixels : leur place se réserve en
    # pixels, sinon elles débordent d'un écran de téléphone.
    reste = (ecran[0] - 2 * marge, ecran[1])
    zoom = cadrage(angle, (2 * demi_x, 2 * demi_y, haut), reste, region.azimut)
    if angle != "dessus":
        # Le bloc et ses altitudes, ensemble, au milieu de l'image.
        km = (MARGE_ETIQUETTES / 2) / 2**zoom
        centre = [round(km * math.cos(a), 1), round(-km * math.sin(a), 1)]
    if avions is not None and not avions.empty:
        en_vol = avions.assign(
            z=((avions["alt"] * 3.28084 - 28_500) / 1000 * pas).round(2),
            s=dans_le_demi_cercle(avions["cap"], region.axe).astype(int),
            # En croisière, l'avion vole à plat.
            pente=0.0,
        )
        taille = (30 if ecran[0] >= 600 else 18) / 2**zoom
        calques.extend(maquettes(en_vol, taille, f"s ? {impair} : {pair}"))
    vue, etat = vue_orbite(angle, zoom, haut / 2, True, region.azimut)
    etat["target"][:2] = centre
    return Carte(
        views=[vue],
        initial_view_state=etat,
        layers=calques,
        map_style=f"{FOND_URL}/style.json",
        tooltip=infobulle(),
    )


# -- Sections ----------------------------------------------------------------


def taille_ecran() -> tuple[float, float]:
    """Taille supposée de la scène, en pixels, selon l'appareil."""
    return (350, 320) if is_handheld() else (1180, 560)


def legende(entrees: list[tuple[str, str]]) -> str:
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
    ecran = taille_ecran()
    nom = st.session_state.get("relief_region")
    nom = nom if nom in REGIONS else next(iter(REGIONS))
    poche = "poche" if is_handheld() else "bureau"
    scene, conformite = etages(nom, POINTS_MAX[poche])
    region = REGIONS[nom]
    brut, quand = maintenant(region.sud, region.nord, region.ouest, region.est)
    avions = pd.DataFrame()
    if not brut.empty:
        pieds = brut["alt"] * 3.28084
        brut = brut[pieds.between(28_500, 41_500) & (brut["vz"].fillna(0).abs() < 1.5)]
        if not brut.empty:
            lon0, lat0 = (region.ouest + region.est) / 2, (region.sud + region.nord) / 2
            avions = preparer(brut.reset_index(drop=True), lon0, lat0)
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
        legende(
            [
                (IMPAIR, f"Avions {region.impair}"),
                (PAIR, f"Avions {region.pair}"),
            ]
        )
    )
    with st.container(key="relief_scene_etages"):
        st.pydeck_chart(
            scene_etages(nom, scene, angle, ecran, avions),
            height=int(ecran[1]),
            key=f"relief_etages_{nom}",
        )
    st.html(
        f'<p class="doux petit">{pluriel(len(avions), "avion")} en croisière {quand}, chacun '
        "tourné dans son sens de vol ; en fond, pâles, "
        f"{nombre(len(scene))} positions de la semaine tirées au hasard. La flèche de chaque "
        "étage donne son sens, vu de côté. La hauteur est dilatée pour séparer des étages "
        "distants de 300 m, et les avions sont grossis. Survolez un avion pour lire son vol ; "
        "vu de dessus, chaque couleur dessine ses routes.</p>"
    )
