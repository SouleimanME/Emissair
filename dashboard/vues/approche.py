"""L'approche en 3D : les avions autour d'un aéroport, et le plan qu'ils suivent.

Autour d'un grand aéroport, chaque avion en vol est dessiné par la maquette de
sa catégorie (`vues.relief`). Sous eux, le plan de descente de chaque piste en
service : personne ne le fournit, il est retrouvé à partir des positions
d'arrivée de la semaine (`ajuster_axes`). Les pentes trouvées tombent sur les
3° d'un ILS, à quelques dizaines de mètres près : 2,9° à Roissy, 3,0° à
Istanbul, sept axes à Chicago O'Hare, trois face à l'ouest et quatre face à
l'est.

Sécurité : les requêtes sont du texte fixe, toutes les valeurs passent en
paramètres liés (bornes calculées ici, code d'aéroport tiré d'une liste de
l'entrepôt). Les étiquettes de la scène sont des codes IATA filtrés, des
distances et une pente.
"""

from __future__ import annotations

import math
import re

import numpy as np
import pandas as pd
import pydeck as pdk
import streamlit as st

from socle.cadre import choix_obligatoire
from socle.entrepot import load, par_version
from socle.texte import nombre, pluriel
from vues import dessins
from vues.fond import FOND_URL, Carte
from vues.relief import (
    ENCRES,
    KM_PAR_DEGRE,
    PHASES,
    cadrage,
    cotes,
    direction,
    etiquettes,
    infobulle,
    legende,
    maintenant,
    maquettes,
    preparer,
    projeter,
    taille_ecran,
    teinte_rgb,
    traits,
    vue_orbite,
)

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

#: Les arrivées de la semaine autour d'un aéroport : la matière du plan de descente.
FINALES_SQL = """
select longitude as lon, latitude as lat, barometric_altitude_m as alt, heading_deg as cap
from marts.fct_aircraft_positions
where not is_on_ground and not is_position_stale
  and flight_phase = 'descente'
  and barometric_altitude_m is not null and heading_deg is not null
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
RAYON_KM = 35
PLAFOND_M = 6000
#: Dilatation des hauteurs de l'approche : une pente de 3° s'y lit à 12°.
DILATATION_APPROCHE = 4
#: Où se lit le plan de descente : en descente, à moins de 22 km de
#: l'aéroport, entre 50 et 1 200 m au-dessus de lui, un avion est en finale.
FINALE_KM, FINALE_BAS_M, FINALE_HAUT_M = 22, 50, 1200
#: Longueur du plan de descente dessiné, depuis le point de toucher.
PLAN_KM = 18

_IATA = re.compile(r"[A-Z0-9]{3}")

#: Les angles proposés : (libellé, élévation, azimut) de la caméra.
ANGLES_APPROCHE = {
    # Les arrivées filent de gauche à droite, vers la piste.
    "biais": ("En perspective", 26, -38),
    "cote": ("De côté", 2, 0),
    "dessus": ("De dessus", 90, 0),
}


# -- Données -----------------------------------------------------------------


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


def _aeroport(code: str) -> pd.Series | None:
    liste = aeroports()
    ligne = liste[liste["code"] == code]
    return None if ligne.empty else ligne.iloc[0]


def ajuster_axes(x, y, h, cap) -> dict | None:
    """Les axes d'approche et leur pente, retrouvés à partir de positions en finale.

    `x`, `y` en km autour de l'aéroport, `h` en km au-dessus de lui, `cap` en
    degrés. Les arrivées d'un même sens sont réparties par écart latéral à
    l'axe : chaque paquet est une piste. Sur chacune, la hauteur se règle sur
    la distance par une droite : sa pente est celle du plan de descente, son
    point d'altitude nulle le point de toucher. Deux passes : les positions à
    plus de quatre écarts médians de la première droite sont écartées.

    Ne garde que les axes vraisemblables : pente de 2 à 4,5°, toucher à moins
    de quelques kilomètres de l'aéroport. Le reste (un aéroport voisin dans le
    champ, un paquet trop maigre) est écarté.
    """
    x, y, h, cap = (np.asarray(v, dtype=float) for v in (x, y, h, cap))
    if len(x) < 15:
        return None
    dizaines = np.round(cap / 10).astype(int) % 36 * 10
    valeurs, comptes = np.unique(dizaines, return_counts=True)
    axes, vus = [], []
    for c0 in valeurs[np.argsort(-comptes)]:
        if (dizaines == c0).sum() < max(15, 0.15 * len(x)):
            break
        if any(abs((c0 - v + 180) % 360 - 180) < 25 for v in vus):
            continue
        vus.append(c0)
        ecart = (cap - c0 + 180) % 360 - 180
        sens = np.abs(ecart) < 15
        # Le cap moyen du sens, plus juste que sa dizaine : sur 20 km, 5° de
        # trop décaleraient l'axe de près de 2 km.
        moyen = math.radians(c0 + float(ecart[sens].mean()))
        u = np.array([math.sin(moyen), math.cos(moyen)])
        n = np.array([math.cos(moyen), -math.sin(moyen)])
        le_long = x[sens] * u[0] + y[sens] * u[1]
        lateral = x[sens] * n[0] + y[sens] * n[1]
        hauteur = h[sens]
        ordre = np.argsort(lateral)
        coupures = np.where(np.diff(lateral[ordre]) > 0.5)[0] + 1
        for paquet in np.split(ordre, coupures):
            if len(paquet) < 15:
                continue
            a, z = le_long[paquet], hauteur[paquet]
            for _ in range(2):
                m, b = np.polyfit(a, z, 1)
                residu = z - (m * a + b)
                garde = np.abs(residu) <= 4 * (np.median(np.abs(residu)) + 1e-6)
                a, z = a[garde], z[garde]
            m, b = np.polyfit(a, z, 1)
            if m >= 0:
                continue
            pente = math.degrees(math.atan(-m))
            toucher = -b / m
            decale = float(np.median(lateral[paquet]))
            if not (2 <= pente <= 4.5 and abs(decale) <= 4 and -7 <= toucher <= 5):
                continue
            axes.append(
                {
                    "cap": round(math.degrees(moyen) % 360, 1),
                    "pente": round(pente, 2),
                    "x": round(float(toucher * u[0] + decale * n[0]), 3),
                    "y": round(float(toucher * u[1] + decale * n[1]), 3),
                    "n": len(paquet),
                    "ecart_m": round(float(np.std(z - (m * a + b))) * 1000),
                }
            )
    if not axes:
        return None
    total = sum(a["n"] for a in axes)
    return {
        "axes": axes,
        "n": total,
        "pente": sum(a["pente"] * a["n"] for a in axes) / total,
        "ecart_m": round(sum(a["ecart_m"] * a["n"] for a in axes) / total),
    }


@par_version
def pistes(code: str) -> dict | None:
    """Les axes d'approche d'un aéroport, retrouvés sur la semaine."""
    a = _aeroport(code)
    if a is None:
        return None
    terrain_km = float(a["altitude_ft"]) * 0.3048 / 1000
    brut = load(FINALES_SQL, boite(a["lat"], a["lon"], FINALE_KM + 2))
    if brut.empty:
        return None
    x, y = projeter(brut["lon"], brut["lat"], a["lon"], a["lat"])
    h = brut["alt"] / 1000 - terrain_km
    garde = (np.hypot(x, y) < FINALE_KM) & h.between(FINALE_BAS_M / 1000, FINALE_HAUT_M / 1000)
    return ajuster_axes(x[garde], y[garde], h[garde], brut.loc[garde, "cap"])


# -- Scène -------------------------------------------------------------------


def plan_de_descente(axe: dict, longueur: float = PLAN_KM, demi_largeur: float = 0.3) -> dict:
    """Le plan d'un axe, en km : du point de toucher vers l'arrière, jusqu'à `longueur`.

    Rend le ruban incliné (« plan »), le rideau qui le relie au sol
    (« rideau »), sa trace au sol (« trace ») et le seuil (« seuil »).
    Les hauteurs sont dilatées comme celles des avions.
    """
    c = math.radians(axe["cap"])
    u = (math.sin(c), math.cos(c))
    n = (math.cos(c), -math.sin(c))
    tx, ty = axe["x"], axe["y"]
    fx, fy = tx - longueur * u[0], ty - longueur * u[1]
    haut = longueur * math.tan(math.radians(axe["pente"])) * DILATATION_APPROCHE

    def r(v: float) -> float:
        return round(v, 3)

    w = demi_largeur
    return {
        "plan": [
            [r(tx + w * n[0]), r(ty + w * n[1]), 0],
            [r(tx - w * n[0]), r(ty - w * n[1]), 0],
            [r(fx - w * n[0]), r(fy - w * n[1]), r(haut)],
            [r(fx + w * n[0]), r(fy + w * n[1]), r(haut)],
        ],
        "rideau": [[r(tx), r(ty), 0], [r(fx), r(fy), 0], [r(fx), r(fy), r(haut)]],
        "trace": [[r(tx), r(ty), 0], [r(fx), r(fy), 0]],
        "seuil": [
            [r(tx + 4 * w * n[0]), r(ty + 4 * w * n[1]), 0],
            [r(tx - 4 * w * n[0]), r(ty - 4 * w * n[1]), 0],
        ],
        "haut": haut,
        "bout": [r(fx), r(fy), r(haut)],
    }


def scene_approche(
    code: str,
    avions: pd.DataFrame,
    plans: dict | None,
    angle: str,
    ecran: tuple[float, float],
) -> Carte:
    """Les avions autour d'un aéroport, et le plan de descente de ses pistes.

    `avions` : préparés par `preparer` autour de l'aéroport ; `plans` : le
    résultat de `ajuster_axes`, ou None.
    """
    a = _aeroport(code)
    terrain = float(a["altitude_ft"]) * 0.3048
    sud, nord, ouest, est = boite(a["lat"], a["lon"], RAYON_KM * 1.2)
    descente = teinte_rgb(PHASES["descente"])
    muet, texte = teinte_rgb(ENCRES["muted"]), teinte_rgb(ENCRES["text"])
    base = (plans["axes"][0]["cap"] - 90) if plans else 0

    anneaux, reperes = [], []
    for rayon in (10, 20, 30):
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

    calques = [
        traits(cotes(sud, nord, ouest, est, a["lon"], a["lat"]), ENCRES["cote"]),
        traits(anneaux, ENCRES["line"]),
    ]
    hauteur = 4.0
    if plans:
        geometries = [plan_de_descente(axe) for axe in plans["axes"]]
        hauteur = max(g["haut"] for g in geometries)
        # Translucides, sans écrire la profondeur : les avions derrière restent visibles.
        transparent = {"depthWriteEnabled": False}
        calques += [
            pdk.Layer(
                "SolidPolygonLayer",
                id="rideaux",
                data=[{"poly": g["rideau"]} for g in geometries],
                get_polygon="poly",
                get_fill_color=[*descente, 22],
                _full3d=True,
                parameters=transparent,
            ),
            pdk.Layer(
                "SolidPolygonLayer",
                id="plans",
                data=[{"poly": g["plan"]} for g in geometries],
                get_polygon="poly",
                get_fill_color=[*descente, 70],
                _full3d=True,
                parameters=transparent,
            ),
            traits([{"p": [*g["plan"], g["plan"][0]]} for g in geometries], PHASES["descente"]),
            traits([{"p": g["trace"]} for g in geometries], ENCRES["line_strong"]),
            traits([{"p": g["seuil"]} for g in geometries], ENCRES["text"]),
        ]
        principal = max(range(len(geometries)), key=lambda k: plans["axes"][k]["n"])
        reperes.append(
            {
                "t": f"{plans['axes'][principal]['pente']:.1f}°".replace(".", ","),
                "pos": geometries[principal]["bout"],
                "c": descente,
                "o": [0, -16],
            }
        )

    if not avions.empty:
        en_vol = avions.assign(
            z=((avions["alt"] - terrain).clip(lower=0) / 1000 * DILATATION_APPROCHE).round(3)
        )
        hauteur = max(hauteur, min(float(en_vol["z"].quantile(0.9)), 12.0))
        couleurs = [teinte_rgb(PHASES[p]) for p in ("montee", "descente", "croisiere")]
        couleur = f"p == 0 ? {couleurs[0]} : (p == 1 ? {couleurs[1]} : {couleurs[2]})"
        # Un fil de chaque avion à son ombre au sol : la hauteur se lit d'un coup d'œil.
        calques += [
            pdk.Layer(
                "LineLayer",
                id="fils",
                data=en_vol[["x", "y", "z"]],
                get_source_position="[x, y, 0]",
                get_target_position=["x", "y", "z"],
                get_color=[*muet, 110],
                get_width=1,
                pickable=False,
            ),
            pdk.Layer(
                "PointCloudLayer",
                id="ombres",
                data=en_vol[["x", "y"]].assign(z=0),
                get_position=["x", "y", "z"],
                get_color=[*muet, 160],
                point_size=3,
                pickable=False,
            ),
        ]
    # Cadré sur le cœur de la scène : l'anneau des 30 km peut déborder.
    zoom = cadrage(angle, (1.3 * RAYON_KM, 1.3 * RAYON_KM, hauteur), ecran, base, ANGLES_APPROCHE)
    if not avions.empty:
        taille = (44 if ecran[0] >= 600 else 24) / 2**zoom
        calques += maquettes(en_vol, taille, couleur)
    calques.append(etiquettes(reperes, 13, "middle", "reperes"))
    # La perspective donne sa profondeur à la scène ; de côté ou de dessus,
    # elle grossirait seulement ce qui est près de la caméra.
    vue, etat = vue_orbite(angle, zoom, hauteur / 4, angle != "biais", base, ANGLES_APPROCHE)
    return Carte(
        views=[vue],
        initial_view_state=etat,
        layers=calques,
        map_style=f"{FOND_URL}/style.json",
        tooltip=infobulle(),
    )


# -- Section -----------------------------------------------------------------


def _degres(valeur: float) -> str:
    return f"{valeur:.1f}".replace(".", ",") + "°"


def render_approche() -> None:
    """Les avions autour d'un grand aéroport, sur le plan de descente de ses pistes."""
    liste = aeroports()
    if liste.empty:
        return
    ecran = taille_ecran()
    options = dict(zip(liste["code"], liste["libelle"], strict=True))
    code = st.session_state.get("relief_aeroport")
    if code not in options:
        code = "LFPG" if "LFPG" in options else next(iter(options))
        st.session_state["relief_aeroport"] = code
    a = _aeroport(code)
    libelle = options[code]
    plans = pistes(code)
    brut, quand = maintenant(*boite(a["lat"], a["lon"], RAYON_KM))
    avions = pd.DataFrame()
    if not brut.empty:
        terrain = float(a["altitude_ft"]) * 0.3048
        brut = brut[brut["alt"] - terrain < PLAFOND_M]
        x, y = projeter(brut["lon"], brut["lat"], a["lon"], a["lat"])
        brut = brut[np.hypot(x, y) <= RAYON_KM]
        if not brut.empty:
            avions = preparer(brut.reset_index(drop=True), a["lon"], a["lat"])
    if plans:
        axes = plans["axes"]
        titre = (
            f"À {libelle}, les arrivées glissent sur un plan incliné à {_degres(plans['pente'])}"
        )
        nombre_axes = "un axe d'approche" if len(axes) == 1 else f"{len(axes)} axes d'approche"
        texte = (
            "Ce plan est celui de l'ILS, le faisceau radio qui guide chaque avion jusqu'à la "
            "piste. Personne ne l'a fourni à Émissair : il est retrouvé à partir de "
            f"{nombre(plans['n'])} positions d'arrivée de la semaine, soit {nombre_axes}, à "
            f"{nombre(plans['ecart_m'])}\u00a0m près en moyenne. On y atterrissait surtout "
            f"{direction(axes[0]['cap'])}."
        )
    else:
        titre = f"Les avions autour de {libelle}, en trois dimensions"
        texte = (
            "Pas assez d'arrivées relevées cette semaine pour retrouver le plan de descente des "
            "pistes ; les avions, eux, sont là."
        )
    with st.container(key="champ_relief"):
        st.html(dessins.champ("Relief", titre))
    gauche, droite, _ = st.columns([2, 3, 2])
    with gauche:
        st.selectbox("Aéroport", list(options), format_func=options.get, key="relief_aeroport")
    with droite:
        angle = choix_obligatoire(
            "Angle", {k: v[0] for k, v in ANGLES_APPROCHE.items()}, key="relief_angle_approche"
        )
    if avions.empty and not plans:
        st.info("Aucun avion en vol autour de cet aéroport pour l'instant.")
        return
    with st.container(key="plein_scene_approche"):
        st.pydeck_chart(
            scene_approche(code, avions, plans, angle, ecran),
            height=int(ecran[1] * 1.1),
            key=f"relief_approche_{code}",
        )
    couleurs = legende(
        [
            (PHASES["descente"], "En descente, et le plan de descente"),
            (PHASES["montee"], "En montée"),
            (PHASES["croisiere"], "En palier"),
        ]
    )
    st.html(
        f'<section class="deux"><div>{couleurs}<p class="doux petit">'
        f"{pluriel(len(avions), 'avion')} en vol {quand}, à moins de "
        f"{RAYON_KM}\u00a0km et de {nombre(PLAFOND_M)}\u00a0m au-dessus du terrain, chacun "
        "avec la silhouette de sa catégorie, son cap et sa pente. Un fil le relie à son ombre "
        "au sol. Les hauteurs sont multipliées par quatre et les avions grossis. Survolez un "
        "avion pour lire son vol, faites glisser pour tourner autour.</p></div>"
        f'<div class="recit"><p>{texte}</p></div></section>'
    )
