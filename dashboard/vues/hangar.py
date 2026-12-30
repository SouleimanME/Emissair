"""Le hangar : chaque type d'avion dessiné à la cote, et le CO₂ qu'il émet.

Les 77 types que le modèle carbone sait estimer sont tous modélisés, à partir
de leurs dimensions publiées (`dbt/emissair/seeds/gabarits_avions.csv`) : le
fuselage, l'aile et ses bouts, les moteurs, la dérive et le train sont calculés
par l'atelier, sans aucun modèle téléchargé. La scène les montre comme un plan :
traits clairs sur fond bleu nuit, cotes et légendes, sous quatre angles. À côté,
ce que l'avion a émis sur les vols complets observés.

La vue d'ensemble range les 77 maquettes à l'échelle, teintées selon leur
sobriété dans leur catégorie. Elle pèse quelques mégaoctets : elle attend
qu'on la demande.

SÉCURITÉ. La seule requête est fixe, sans paramètre. Le type choisi est une
clé du référentiel de l'atelier, jamais un morceau de SQL ni de chemin.
"""

from __future__ import annotations

import math
from functools import cache

import duckdb
import pandas as pd
import pydeck as pdk
import streamlit as st
from pydeck.types import String as Litteral

from atelier.gabarits import Gabarit, gabarits
from socle.cadre import choix_obligatoire
from socle.entrepot import load
from socle.texte import decimal, jour_lisible, nombre
from socle.theme import is_handheld, rgb
from vues import dessins, modeles
from vues.carbone import CATEGORIES_CARBONE
from vues.fond import Carte
from vues.plan import ANGLES, FOND_ETIQUETTE, TRAIT, calque_textes, metres, scene_plan
from vues.relief import NOMS_GABARITS, TYPES, categories

EN_LETTRES = {2: "Deux", 3: "Trois", 4: "Quatre"}

SQL_PAR_TYPE = """
    select aircraft_type as type,
           count(*) as vols,
           sum(co2_kg) / 1000 as co2_tonnes,
           sum(seats * distance_km) as sieges_km,
           sum(co2_kg) * 1000 / nullif(sum(seats * distance_km), 0) as g_co2_siege_km,
           avg(distance_km) as distance_moyenne_km,
           avg(co2_kg_par_siege) as co2_siege_kg,
           min(first_seen) as debut,
           max(last_seen) as fin
    from marts.fct_vols_co2
    where aircraft_type is not null and seats > 0 and distance_km > 0
    group by aircraft_type
"""


def emissions_par_type() -> pd.DataFrame:
    """Le bilan de chaque type sur les vols complets ; vide si l'entrepôt ne le porte pas."""
    try:
        return load(SQL_PAR_TYPE)
    except duckdb.CatalogException:
        return pd.DataFrame()  # la table arrive avec la prochaine mise à jour de l'entrepôt


def types_du_hangar() -> list[str]:
    """Les codes, rangés par catégorie puis par nom."""
    ordre = {c: i for i, c in enumerate(CATEGORIES_CARBONE)}
    cat = categories()
    return sorted(gabarits(), key=lambda c: (ordre.get(cat.get(c), 9), gabarits()[c].nom))


def type_par_defaut(bilan: pd.DataFrame) -> str:
    """Le type le plus observé, l'A320neo à défaut."""
    if not bilan.empty:
        observes = bilan[bilan["type"].isin(gabarits())]
        if not observes.empty:
            return str(observes.sort_values("vols").iloc[-1]["type"])
    return "A20N"


# -- La flotte à l'échelle ---------------------------------------------------------------

#: Largeur d'une rangée de la vue d'ensemble, en mètres : au-delà, elle passe à la ligne.
LARGEUR_RANGEE_M = 560
#: Les teintes de la sobriété, relative à la moyenne de la catégorie : sobre, moyen, gourmand.
SOBRE, MOYEN, GOURMAND, INCONNU = "#7FB4EC", "#E9E1CC", "#E39A4F", "#5C6975"


def teinte(rapport: float | None) -> list[int]:
    """La teinte d'un type selon son rapport à la moyenne de sa catégorie (1 = la moyenne)."""
    if rapport is None or not math.isfinite(rapport):
        return list(rgb(INCONNU))
    t = max(-1.0, min(1.0, (rapport - 1) / 0.2))
    a, b = (rgb(MOYEN), rgb(SOBRE)) if t < 0 else (rgb(MOYEN), rgb(GOURMAND))
    return [round(x + abs(t) * (y - x)) for x, y in zip(a, b, strict=True)]


def rapports(bilan: pd.DataFrame, cat: dict[str, str]) -> dict[str, float]:
    """Le CO₂ par siège-km de chaque type, rapporté à la moyenne de sa catégorie."""
    if bilan.empty:
        return {}
    b = bilan.assign(categorie=bilan["type"].map(cat)).dropna(subset=["categorie"])
    moyenne = b.groupby("categorie").apply(
        lambda p: p["co2_tonnes"].sum() * 1e6 / p["sieges_km"].sum(), include_groups=False
    )
    return {
        t: float(gk / moyenne[c])
        for t, gk, c in zip(b["type"], b["g_co2_siege_km"], b["categorie"], strict=True)
        if pd.notna(gk)
    }


def rangement(codes: list[str], bilan: pd.DataFrame, cat: dict[str, str]) -> list[dict]:
    """La place de chaque type : par catégorie, du plus sobre au moins sobre, à l'échelle."""
    g_km = dict(zip(bilan["type"], bilan["g_co2_siege_km"], strict=True)) if not bilan.empty else {}
    places, y = [], 0.0
    for categorie in CATEGORIES_CARBONE:
        ici = [c for c in codes if cat.get(c) == categorie]
        ici.sort(key=lambda c: (pd.isna(g_km.get(c)), g_km.get(c) or 0, gabarits()[c].nom))
        if not ici:
            continue
        rangee: list[str] = []
        largeur = 0.0
        for code in ici + [None]:
            g = gabarits().get(code) if code else None
            if code is None or (rangee and largeur + g.envergure > LARGEUR_RANGEE_M):
                profondeur = max(gabarits()[c].longueur for c in rangee)
                x = -largeur / 2
                for c in rangee:
                    e = gabarits()[c].envergure
                    places.append(
                        {"code": c, "x": x + e / 2, "y": y - profondeur / 2, "titre": categorie}
                    )
                    x += e + 8
                y -= profondeur + 22
                rangee, largeur = [], 0.0
            if code is not None:
                rangee.append(code)
                largeur += g.envergure + 8
    return places


def scene_flotte(bilan: pd.DataFrame, cat: dict[str, str], ecran: tuple[float, float]) -> Carte:
    """Les 77 maquettes à l'échelle, rangées et teintées selon leur sobriété."""
    codes = list(gabarits())
    places = rangement(codes, bilan, cat)
    rapport = rapports(bilan, cat)
    g_km = dict(zip(bilan["type"], bilan["g_co2_siege_km"], strict=True)) if not bilan.empty else {}
    calques = []
    for p in places:
        code = p["code"]
        g = gabarits()[code]
        mesure = g_km.get(code)
        detail = (
            f"{decimal(mesure, 0)} g de CO₂ par siège-km"
            if mesure is not None and pd.notna(mesure)
            else "Pas encore de vol complet observé"
        )
        calques.append(
            pdk.Layer(
                "ScenegraphLayer",
                id=f"flotte_{code}",
                data=[{"p": [round(p["x"], 2), round(p["y"], 2), 0], "nom": g.nom, "d": detail}],
                scenegraph=Litteral(modeles.url(code, "maquette")),
                get_position="p",
                # Le nez vers le sud, face à la caméra.
                get_orientation=[0, 0, 90],
                get_color=teinte(rapport.get(code)),
                size_scale=1,
                _lighting=Litteral("pbr"),
                pickable=True,
            )
        )
    noms = [
        {
            "pos": [round(p["x"], 1), round(p["y"] - gabarits()[p["code"]].longueur / 2 - 5, 1), 0],
            "t": p["code"],
        }
        for p in places
    ]
    calques.append(calque_textes(noms, TRAIT, "codes_flotte", 11, "middle", cadre=False))
    titres = {}
    for p in places:
        titres.setdefault(p["titre"], p)
    calques.append(
        calque_textes(
            [
                {
                    "pos": [-LARGEUR_RANGEE_M / 2 - 30, round(p["y"], 1), 0],
                    "t": CATEGORIES_CARBONE[t],
                }
                for t, p in titres.items()
            ],
            TRAIT,
            "rangees",
            13,
            "end",
            cadre=False,
        )
    )
    xs = [p["x"] for p in places]
    ys = [p["y"] for p in places]
    largeur = max(xs) - min(xs) + 2 * 80 + 160
    profondeur = max(ys) - min(ys) + 120
    zoom = math.log2(min(ecran[0] / largeur, ecran[1] / (profondeur * math.sin(math.radians(52)))))
    centre = [round((max(xs) + min(xs)) / 2 - 60, 1), round((max(ys) + min(ys)) / 2, 1), 0]
    vue = pdk.View(type="OrbitView", controller=True, orthographic=True)
    etat = {
        "target": centre,
        "rotationX": 52,
        "rotationOrbit": 0,
        "zoom": round(zoom, 3),
        "minZoom": round(zoom - 1, 3),
        "maxZoom": round(zoom + 4, 3),
    }
    infobulle = {
        "html": "<b>{nom}</b><br/>{d}",
        "style": {
            "backgroundColor": FOND_ETIQUETTE,
            "color": TRAIT,
            "fontFamily": "Archivo, sans-serif",
            "fontSize": "13px",
            "border": f"1px solid {TRAIT}",
            "borderRadius": "3px",
        },
    }
    return Carte(
        views=[vue], initial_view_state=etat, layers=calques, map_style=None, tooltip=infobulle
    )


# -- Les textes de la page ---------------------------------------------------------------


@cache
def sieges() -> dict[str, int]:
    """Les sièges de la configuration typique de chaque type, d'après le référentiel dbt."""
    if not TYPES.is_file():
        return {}
    table = pd.read_csv(TYPES, usecols=["type", "sieges"])
    return dict(zip(table["type"], table["sieges"].astype(int), strict=True))


def moteurs(g: Gabarit) -> str:
    """« Deux réacteurs sous l'aile, soufflante de 2,03 m »."""
    nombre_ = EN_LETTRES.get(g.moteurs, str(g.moteurs))
    if g.helice:
        return f"{nombre_} turbopropulseurs, hélices de {metres(g.diametre_moteur)}"
    place = "sous l'aile" if g.position_moteurs == "aile" else "à l'arrière du fuselage"
    return f"{nombre_} réacteurs {place}, soufflante de {metres(g.diametre_moteur)}"


def cartouche(g: Gabarit, code: str, categorie: str | None) -> str:
    """Le cartouche du plan : ce qu'un dessinateur écrit dans le coin de sa feuille.

    Tout vient du référentiel du dépôt, mais passe quand même par l'échappement.
    """
    cases = [
        ("Désignation", g.nom, "large"),
        ("Code OACI", code, ""),
        ("Catégorie", NOMS_GABARITS.get(categorie or "", "—"), ""),
        ("Longueur", metres(g.longueur), ""),
        ("Envergure", metres(g.envergure), ""),
        ("Hauteur", metres(g.hauteur), ""),
        ("Sièges", f"{sieges().get(code, 0)} en configuration type", ""),
        ("Motorisation", moteurs(g), "tres-large"),
    ]
    return (
        '<dl class="cartouche">'
        + "".join(
            f'<div class="{classe}"><dt>{dessins.texte(nom)}</dt><dd>{dessins.texte(valeur)}</dd></div>'
            for nom, valeur, classe in cases
        )
        + "</dl>"
    )


def titre(g: Gabarit, ligne: pd.Series | None) -> str:
    if ligne is None:
        return f"{dessins.texte(g.nom)}, à la cote"
    # Le caractère invisible après le trait garde « 737-800 » sur une seule ligne.
    nom = dessins.texte(g.nom).replace("-", "-\u2060")
    return (
        f"{nom} : {decimal(ligne['g_co2_siege_km'], 0)}\u00a0g de CO<sub>2</sub> "
        "par siège et par kilomètre"
    )


def chapeau(ligne: pd.Series | None, rapport: float | None, categorie: str | None) -> str:
    if ligne is None:
        return (
            "Aucun vol complet de ce type n'a encore été observé : son plan est là, son bilan "
            "viendra avec les prochains passages."
        )
    texte = (
        f"Sur {nombre(ligne['vols'])} vols complets observés, du "
        f"{jour_lisible(ligne['debut'])} au {jour_lisible(ligne['fin'])}"
    )
    texte += "" if texte.endswith(".") else "."
    if rapport is not None and categorie in CATEGORIES_CARBONE:
        ecart = round(100 * (rapport - 1))
        nom = CATEGORIES_CARBONE[categorie].lower()
        if ecart == 0:
            texte += f" Autant que la moyenne des {nom}."
        else:
            sens = "moins" if ecart < 0 else "plus"
            texte += f" {abs(ecart)}\u00a0% de {sens} que la moyenne des {nom}."
    return texte


def tonnage(tonnes: float) -> tuple[str, str]:
    """« 1 544 969 t » sortait de sa colonne : au-delà du million, on compte en millions."""
    if tonnes >= 1e6:
        millions = decimal(tonnes / 1e6, 1)
        return f"{millions}\u00a0million{'s' if tonnes >= 2e6 else ''}", "de tonnes de CO₂ émises"
    return f"{nombre(tonnes)}\u00a0t", "de CO₂ émises sur ces vols"


def bilan_du_type(ligne: pd.Series) -> str:
    """Quatre chiffres, du plus parlant au plus large."""
    chiffres = [
        (
            f"{decimal(ligne['co2_siege_kg'], 0)}\u00a0kg",
            f"de CO₂ par siège, sur un vol moyen de {nombre(ligne['distance_moyenne_km'])}\u00a0km",
        ),
        (nombre(ligne["vols"]), "vols complets observés"),
        tonnage(float(ligne["co2_tonnes"])),
    ]
    return (
        '<ul class="bilan-type">'
        + "".join(f"<li><b>{v}</b>{dessins.texte(m)}</li>" for v, m in chiffres)
        + "</ul>"
    )


def classement_de_categorie(code: str, bilan: pd.DataFrame, cat: dict[str, str]) -> str:
    """Les types de la même catégorie, du plus sobre au moins sobre ; le choisi en bleu."""
    categorie = cat.get(code)
    ici = bilan[bilan["type"].map(cat) == categorie].dropna(subset=["g_co2_siege_km"])
    ici = ici[ici["type"].isin(gabarits())].sort_values("g_co2_siege_km")
    if len(ici) < 2:
        return ""
    barres = [
        dessins.Barre(
            gabarits()[t].nom,
            float(gk),
            f"{decimal(gk, 0)} g",
            ton="bleu" if t == code else "gris",
        )
        for t, gk in zip(ici["type"], ici["g_co2_siege_km"], strict=True)
    ]
    nom = CATEGORIES_CARBONE.get(categorie, "").lower()
    return (
        f"<section><h2>Parmi les {dessins.texte(nom)}</h2>"
        '<p class="doux">CO<sub>2</sub> par siège et par kilomètre, sur les vols complets '
        "observés. La distance compte : un avion qui fait surtout des vols courts paie plus "
        "souvent son décollage.</p>"
        f"{dessins.classement(barres, 'CO₂ par siège et par kilomètre, par type', large=True)}</section>"
    )


# -- La page ------------------------------------------------------------------------------


def render_hangar() -> None:
    """Chaque type d'avion, dessiné à la cote, et ce qu'il émet."""
    bilan = emissions_par_type()
    cat = categories()
    codes = types_du_hangar()
    if st.session_state.get("hangar_type") not in codes:
        st.session_state["hangar_type"] = type_par_defaut(bilan)
    ouverture = st.container()
    choix, vue = st.columns([3, 2], vertical_alignment="bottom")
    with choix:
        code = st.selectbox(
            "Type d'avion",
            codes,
            format_func=lambda c: f"{gabarits()[c].nom} ({c})",
            key="hangar_type",
        )
    with vue:
        angle = choix_obligatoire("Angle", {k: v[0] for k, v in ANGLES.items()}, key="hangar_angle")
    g = gabarits()[code]
    trouve = bilan[bilan["type"] == code] if not bilan.empty else bilan
    ligne = trouve.iloc[0] if not trouve.empty else None
    rapport = rapports(bilan, cat).get(code)
    ouverture.html(
        f"<section><h2>{titre(g, ligne)}</h2>"
        f'<p class="doux">{chapeau(ligne, rapport, cat.get(code))}</p></section>'
    )

    poche = is_handheld()
    ecran = (390, 320) if poche else (1440, 660)
    with st.container(key="plein_hangar_plan"):
        st.pydeck_chart(
            scene_plan(code, angle, ecran, legender=not poche),
            height=ecran[1],
            key=f"hangar_{code}_{angle}",
        )
        st.html(cartouche(g, code, cat.get(code)))
    st.html(
        '<p class="doux petit">Modélisé d\'après les dimensions publiées par le constructeur : '
        "proportions et formes sont celles du type, les détails sont simplifiés. Faites tourner "
        "le plan à la souris ou au doigt.</p>"
    )
    if ligne is not None:
        st.html(
            '<section class="deux"><div><h2>Ce qu\'il a émis</h2>'
            '<p class="doux">Carburant du décollage, de l\'atterrissage et de la croisière, '
            "d'après le guide EMEP/EEA, multiplié par 3,15 pour le CO<sub>2</sub>.</p></div>"
            f"{bilan_du_type(ligne)}</section>"
        )
        st.html(classement_de_categorie(code, bilan, cat))

    st.html(
        "<section><h2>Toute la flotte, à l'échelle</h2>"
        '<p class="doux">Les 77 types côte à côte, du plus sobre au moins sobre de sa '
        "catégorie. La vue charge quelques mégaoctets de maquettes : elle s'ouvre sur "
        "demande.</p></section>"
    )
    if st.toggle("Ranger les 77 types côte à côte", key="hangar_flotte"):
        modeles.chauffer()
        with st.spinner("Les maquettes sortent de l'atelier…"):
            scene = scene_flotte(bilan, cat, ecran)
        st.html(
            legende_flotte()
            if not bilan.empty
            else '<p class="doux petit">Sans vols observés, les maquettes restent grises.</p>'
        )
        with st.container(key="plein_hangar_flotte"):
            st.pydeck_chart(scene, height=ecran[1], key="hangar_flotte_carte")
        st.html(
            '<p class="doux petit">Survolez une maquette pour lire son nom et son CO₂ par '
            "siège-km.</p>"
        )


def legende_flotte() -> str:
    entrees = [
        (SOBRE, "20 % sous la moyenne de sa catégorie"),
        (MOYEN, "dans la moyenne"),
        (GOURMAND, "20 % au-dessus"),
        (INCONNU, "pas encore observé"),
    ]
    return (
        '<p class="cles-relief">'
        + "".join(f'<span><i style="background:{c}"></i>{t}</span>' for c, t in entrees)
        + "</p>"
    )
