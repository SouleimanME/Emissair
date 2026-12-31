"""Les dessins du site : des chiffres qu'on lit sans légende.

Un avion dessiné vaut un avion, une traînée est une distance à la moyenne, un
bloc est un passage du pipeline. Tout est écrit ici, côté serveur, en HTML et
en SVG : pas de script, donc rien à attendre ni à exécuter dans le navigateur.

Les courbes s'étirent à la largeur de l'écran (`preserveAspectRatio="none"`) ;
les textes sont posés dessus en HTML, à leur vraie taille, sur un téléphone
comme sur un grand écran. Ce qu'on lit au survol est déjà dans la page : le
CSS le montre (`client/rubriques.css`).

SÉCURITÉ. Les noms viennent de sources extérieures : chacun passe par `texte`.
"""

from __future__ import annotations

import html
import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from itertools import pairwise
from typing import NamedTuple
from urllib.parse import quote
from zoneinfo import ZoneInfo

import pandas as pd

from socle.texte import decimal, jour_lisible

PARIS = ZoneInfo("Europe/Paris")


def texte(valeur, sinon: str = "") -> str:
    """Un texte venu des données, prêt pour la page ; `sinon` quand il manque."""
    if valeur is None or (isinstance(valeur, float) and math.isnan(valeur)) or valeur is pd.NA:
        return sinon
    propre = str(valeur).strip()
    return html.escape(propre) if propre and propre.lower() != "nan" else sinon


#: OurAirports range ces aéroports dans la commune où ils sont bâtis, que
#: personne ne reconnaît : Ferno pour Malpensa, Segrate pour Linate.
VILLES_CONNUES = {
    "MXP": "Milan Malpensa",
    "LIN": "Milan Linate",
    "BGY": "Milan Bergame",
    "TRN": "Turin",
    "VRN": "Vérone",
}


def ville(ligne, sinon: str = "") -> str:
    """Le nom court : « Sydney » pour « Sydney (Mascot) », « London Gatwick » s'il y en a plusieurs."""
    if connue := VILLES_CONNUES.get(getattr(ligne, "airport_iata_code", None)):
        return connue
    genre = getattr(ligne, "airport_type", None)
    nom = texte(ligne.airport_label).split(" (")[0].removesuffix(" Airport")
    commune = texte(ligne.airport_municipality).split(" (")[0].split(",")[0]
    if isinstance(genre, str) and genre != "large_airport" and nom:
        # « Phoenix » désigne le grand aéroport, pas l'aérodrome de Deer Valley.
        return nom
    partagee = getattr(ligne, "ville_partagee", False)
    if pd.notna(partagee) and partagee and nom and commune:
        nom = nom.removesuffix(" International")
        dite = commune in nom or nom.startswith(commune.split()[0])
        return nom if dite else f"{commune} {nom}"
    return commune or texte(ligne.airport_label, sinon)


def entier(valeur: float) -> str:
    return decimal(valeur, 0)


def champ(page: str, titre: str, chapeau: str = "") -> str:
    """L'ouverture d'une page : la question, en grand, sur le ciel."""
    dessous = f"<p>{chapeau}</p>" if chapeau else ""
    return (
        f'<div class="ouverture" data-champ="{html.escape(page)}">'
        f'<div role="heading" aria-level="1" class="grand">{titre}</div>{dessous}</div>'
    )


# ---------------------------------------------------------------------------
# Un classement : un nom, une barre, sa valeur
# ---------------------------------------------------------------------------
class Barre(NamedTuple):
    nom: str
    longueur: float
    #: Ce qui s'écrit au bout : la mesure, avec son unité.
    valeur: str
    note: str = ""
    #: Un mot de `client/rubriques.css` : `gris`, `bleu`, `bon`, `alerte`.
    ton: str = ""
    #: Une couleur exacte, quand la barre sert aussi de légende à la carte.
    couleur: str = ""


def classement(barres: Sequence[Barre], legende: str, fort: float = 0, large: bool = False) -> str:
    """Des barres horizontales, chacune avec son nom et sa valeur : ni axe, ni légende.

    `fort` est la longueur d'une barre pleine ; deux listes voisines la partagent.
    `large` range la liste sur deux colonnes quand elle a toute la page.
    """
    fort = fort or max((b.longueur for b in barres), default=0) or 1
    lignes = "".join(
        f'<li{f" class={b.ton}" if b.ton else ""} style="--l:{100 * b.longueur / fort:.1f}%'
        f'{f";--c:{b.couleur}" if b.couleur else ""}">'
        f'<span class="nom">{texte(b.nom)}{f"<small>{texte(b.note)}</small>" if b.note else ""}</span>'
        f"{'<i></i>' if b.longueur else ''}<b>{texte(b.valeur)}</b></li>"
        for b in barres
    )
    rangs = f' style="--rangs:{math.ceil(len(barres) / 2)}"' if large else ""
    return (
        f'<ul class="classement{" large" if large else ""}"{rangs} '
        f'aria-label="{html.escape(legende)}">{lignes}</ul>'
    )


#: Du plus rose au plus bleu : assez de pas pour sept parts voisines.
TEINTES_BANDE = ("#FF78A9", "#C98BD0", "#8FBDF5", "#5F8FD0", "#456B9E", "#38577F", "#2E4666")


def bande(parts: Sequence[Barre], legende: str) -> str:
    """Cent pour cent, coupés en parts : une seule bande, et ce que vaut chaque morceau.

    Pour des parts qui font un tout ; un classement se dessine avec `classement`.
    """
    parts = [p for p in parts if p.longueur > 0]
    teintes = [p.couleur or TEINTES_BANDE[min(k, 6)] for k, p in enumerate(parts)]
    total = sum(p.longueur for p in parts) or 1
    morceaux = "".join(
        f'<i style="--l:{1000 * p.longueur / total:.0f};--c:{c}"></i>'
        for p, c in zip(parts, teintes, strict=True)
    )
    dits = "".join(
        f'<li style="--c:{c}"><b>{texte(p.valeur)}</b>{texte(p.nom)}</li>'
        for p, c in zip(parts, teintes, strict=True)
    )
    return (
        f'<div class="bande"><div aria-hidden="true">{morceaux}</div>'
        f'<ul aria-label="{html.escape(legende)}">{dits}</ul></div>'
    )


def cartes(*mesures: tuple[str, str, str]) -> str:
    """Quelques chiffres côte à côte : un libellé, une valeur, une précision."""
    return (
        '<dl class="cartes">'
        + "".join(
            f"<div><dt>{texte(libelle)}</dt><dd><b>{texte(valeur)}</b>"
            f"{f'<span>{texte(note)}</span>' if note else ''}</dd></div>"
            for libelle, valeur, note in mesures
        )
        + "</dl>"
    )


def fiche(champs: Mapping[str, str]) -> str:
    """Un nom et une valeur par ligne, échappés : ils viennent de registres publics."""
    return (
        '<dl class="fiche">'
        + "".join(
            f"<div><dt>{texte(nom)}</dt><dd>{texte(valeur)}</dd></div>"
            for nom, valeur in champs.items()
        )
        + "</dl>"
    )


class Html(str):
    """Du HTML déjà échappé, qu'un tableau écrit tel quel."""


def tableau(colonnes: Sequence[str], lignes: Iterable[Sequence[str]]) -> str:
    """Un petit tableau, lu en entier : sur un téléphone, chaque ligne devient une fiche.

    Les cellules sont échappées ; une cellule `Html` passe telle quelle.
    """
    corps = "".join(
        "<tr>"
        + "".join(
            f'<td data-c="{html.escape(c)}">{v if isinstance(v, Html) else texte(v)}</td>'
            for c, v in zip(colonnes, ligne, strict=True)
        )
        + "</tr>"
        for ligne in lignes
    )
    entete = "".join(f'<th scope="col">{html.escape(c)}</th>' for c in colonnes)
    return f'<table class="tableau"><thead><tr>{entete}</tr></thead><tbody>{corps}</tbody></table>'


# ---------------------------------------------------------------------------
# Le ciel de Paris, heure par heure
# ---------------------------------------------------------------------------
#: Hauteur du soleil (degrés) et couleur du ciel. Entre deux, on mélange.
_CIEL = (
    (-16, (31, 53, 94)),
    (-8, (52, 82, 136)),
    (-2, (196, 120, 122)),
    (2, (246, 190, 142)),
    (8, (176, 214, 238)),
    (18, (134, 190, 234)),
)
_LAT, _LON = 48.86, 2.35


def hauteur_du_soleil(instant: pd.Timestamp) -> float:
    """Hauteur du soleil à Paris, en degrés ; au degré près, assez pour un ciel."""
    utc = instant.tz_convert("UTC")
    declinaison = math.radians(-23.44 * math.cos(2 * math.pi * (utc.dayofyear + 10) / 365.25))
    angle = math.radians((utc.hour + utc.minute / 60 + _LON / 15 - 12) * 15)
    lat = math.radians(_LAT)
    return math.degrees(
        math.asin(
            math.sin(lat) * math.sin(declinaison)
            + math.cos(lat) * math.cos(declinaison) * math.cos(angle)
        )
    )


def couleur_du_ciel(instant: pd.Timestamp) -> str:
    h = hauteur_du_soleil(instant)
    if h <= _CIEL[0][0]:
        return f"rgb{_CIEL[0][1]}".replace(" ", "")
    for (bas, a), (haut, b) in pairwise(_CIEL):
        if h <= haut:
            t = (h - bas) / (haut - bas)
            melange = tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=True))
            return f"rgb{melange}".replace(" ", "")
    return f"rgb{_CIEL[-1][1]}".replace(" ", "")


def _degrade(nom: str, instants: Sequence[pd.Timestamp]) -> str:
    n = max(len(instants) - 1, 1)
    arrets = "".join(
        f'<stop offset="{i / n:.3f}" stop-color="{couleur_du_ciel(t)}"/>'
        for i, t in enumerate(instants)
    )
    return f'<defs><linearGradient id="{nom}">{arrets}</linearGradient></defs>'


def _ligne(points: Iterable[tuple[float, float]]) -> str:
    return "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points)


#: Les traits gardent leur épaisseur quand le dessin s'étire.
_TRAITS = (
    "<style>.trait{fill:none;stroke-width:3px;vector-effect:non-scaling-stroke}"
    ".fin{stroke-width:1.5px}</style>"
)


def _toile(contenu: str, legende: str = "", classe: str = "") -> str:
    """Un dessin étiré à la taille de sa boîte.

    Servi comme une IMAGE : `st.html` retire tout SVG écrit dans la page, et
    une image n'exécute jamais rien.
    """
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000" '
        f'preserveAspectRatio="none">{_TRAITS}{contenu}</svg>'
    )
    habit = f' class="{classe}"' if classe else ""
    return f'<img{habit} alt="{html.escape(legende)}" src="data:image/svg+xml,{quote(svg)}">'


def _colonnes(cases: Iterable[tuple[float, str, str]]) -> str:
    """Une colonne par heure : au survol, un repère et sa valeur."""
    colonnes = "".join(
        f'<i style="--y:{y / 10:.1f}%"><span><b>{valeur}</b>{quand}</span></i>'
        for y, valeur, quand in cases
    )
    return f'<div class="heures" aria-hidden="true">{colonnes}</div>'


def _a_paris(instant: pd.Timestamp) -> str:
    ici = instant.tz_convert(PARIS)
    return f"{jour_lisible(ici)}, {ici.hour} h à Paris"


def ciel_prevu(observe: pd.DataFrame, points: pd.DataFrame) -> str:
    """Le trafic des deux derniers jours, puis les 24 heures prévues, sous le ciel de Paris."""
    instants = [*observe["heure"], *points["heure"]]
    haut = 1.18 * max(observe["en_vol"].max(), points["haut"].max())
    n = len(instants) - 1
    k = len(observe) - 1

    def x(i: float) -> float:
        return 1000 * i / n

    def y(v: float) -> float:
        return 1000 * (1 - v / haut)

    vu = [(x(i), y(v)) for i, v in enumerate(observe["en_vol"])]
    prevu = [vu[-1], *((x(k + 1 + i), y(v)) for i, v in enumerate(points["prevision"]))]
    bas = [vu[-1], *((x(k + 1 + i), y(v)) for i, v in enumerate(points["bas"]))]
    sommet = [vu[-1], *((x(k + 1 + i), y(v)) for i, v in enumerate(points["haut"]))]
    dessin = (
        _degrade("ciel72", instants) + '<rect width="1000" height="1000" fill="url(#ciel72)"/>'
        f'<path d="{_ligne(vu)}V1000H0Z" fill="#081120"/>'
        f'<path d="{_ligne(prevu)}V1000H{x(k):.1f}Z" fill="#081120" opacity=".72"/>'
        f'<path d="{_ligne([*sommet, *reversed(bas)])}Z" fill="#FF78A9" opacity=".5"/>'
        f'<path class="trait" d="{_ligne(prevu)}" stroke="#fff"/>'
        f'<path class="trait" d="{_ligne(vu)}" stroke="#FF78A9"/>'
    )
    cases = [
        (y(v), f"{entier(v)} avions", _a_paris(t))
        for t, v in zip(instants, [*observe["en_vol"], *points["prevision"]], strict=True)
    ]
    midis = "".join(
        f'<span style="left:{x(i) / 10:.2f}%">{jour_lisible(t.tz_convert(PARIS))}</span>'
        for i, t in enumerate(instants)
        if t.tz_convert(PARIS).hour == 12 and 0.05 < i / n < 0.95
    )
    dernier = points.iloc[-1]
    legende = (
        f"Avions en vol sur {k} heures, puis prévision sur {len(points)} heures : "
        f"{entier(dernier['prevision'])} à la fin."
    )
    return (
        f'<div class="courbe ciel72">{_toile(dessin, legende)}'
        f'<p class="bascule" style="left:{x(k) / 10:.2f}%"><span>relevé</span><span>prévu</span></p>'
        f'<p class="midis" aria-hidden="true">{midis}</p>{_colonnes(cases)}</div>'
    )


def journee_moyenne(par_heure: Sequence[float], jour: pd.Timestamp) -> str:
    """Vingt-quatre heures d'une journée moyenne, à l'heure de Paris."""
    valeurs = [*par_heure, par_heure[0]]
    haut = 1.2 * max(valeurs)
    minuit = pd.Timestamp(datetime(jour.year, jour.month, jour.day, tzinfo=PARIS))

    def x(h: float) -> float:
        return 1000 * h / 24

    def y(v: float) -> float:
        return 1000 * (1 - v / haut)

    # Une courbe lisse qui passe par chaque heure (Catmull-Rom).
    trace = f"M0 {y(valeurs[0]):.1f}"
    for i in range(24):
        p, q, r, s = valeurs[(i + 23) % 24], valeurs[i], valeurs[i + 1], valeurs[(i + 2) % 24]
        trace += (
            f"C{x(i + 1 / 3):.1f} {y(q + (r - p) / 6):.1f} {x(i + 2 / 3):.1f} "
            f"{y(r - (s - q) / 6):.1f} {x(i + 1):.1f} {y(r):.1f}"
        )
    dessin = (
        _degrade("ciel24", [minuit + pd.Timedelta(hours=h) for h in range(25)])
        + '<rect width="1000" height="1000" fill="url(#ciel24)"/>'
        f'<path d="{trace}V1000H0Z" fill="#081120"/>'
        f'<path class="trait" d="{trace}" stroke="#FF78A9"/>'
    )
    creux = min(range(24), key=par_heure.__getitem__)
    pic = max(range(24), key=par_heure.__getitem__)
    reperes = "".join(
        f'<p class="repere{" bord-d" if h > 20 else " bord-g" if h < 3 else ""}" '
        f'style="left:{x(h) / 10:.2f}%;top:{y(valeurs[h]) / 10:.2f}%">{entier(valeurs[h])}</p>'
        for h in (creux, pic)
    )
    cases = [(y(valeurs[h]), f"{entier(valeurs[h])} avions", f"à {h} h") for h in range(24)]
    axe = "".join(f"<span>{mot}</span>" for mot in ("minuit", "6 h", "midi", "18 h", "minuit"))
    legende = (
        f"Avions en vol au fil d'une journée moyenne : {entier(valeurs[creux])} à {creux} heures, "
        f"{entier(valeurs[pic])} à {pic} heures, heure de Paris."
    )
    return (
        f'<div class="courbe jour24">{_toile(dessin, legende)}{reperes}{_colonnes(cases)}</div>'
        f'<p class="axe24" aria-hidden="true">{axe}</p>'
    )


def _doux(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


#: Les phases d'un vol, dans les couleurs de la carte.
MONTEE, CROISIERE, DESCENTE = "#8FBDF5", "#FF78A9", "#E8B45C"


def profil(montent: int, croisent: int, descendent: int, au_sol: int) -> str:
    """Un vol vu de profil, le trait épais comme le nombre d'avions qui y sont."""
    fort = max(montent, croisent, descendent, 1)
    a, b, c = (max(28.0, 320 * n / fort) for n in (montent, croisent, descendent))
    dessus, dessous = [], []
    for x in range(0, 1001, 10):
        monte, descend = _doux((x - 40) / 250), _doux((x - 710) / 250)
        milieu = 840 - 620 * (monte - descend)
        e = a + (b - a) * _doux((x - 190) / 130) + (c - b) * _doux((x - 690) / 130)
        dessus.append((x, milieu - e / 2))
        dessous.append((x, milieu + e / 2))
    traits = (
        '<defs><linearGradient id="phases">'
        f'<stop offset=".2" stop-color="{MONTEE}"/><stop offset=".32" stop-color="{CROISIERE}"/>'
        f'<stop offset=".68" stop-color="{CROISIERE}"/><stop offset=".8" stop-color="{DESCENTE}"/>'
        f'</linearGradient></defs><path d="{_ligne([*dessus, *reversed(dessous)])}Z" '
        'fill="url(#phases)"/>'
    )
    legende = (
        f"{entier(montent)} avions montent, {entier(croisent)} sont en croisière, "
        f"{entier(descendent)} descendent, {entier(au_sol)} sont au sol."
    )
    dits = "".join(
        f'<li style="--c:{teinte}"><b>{entier(n)}</b>{mot}</li>'
        for n, mot, teinte in (
            (montent, "montent", MONTEE),
            (croisent, "en croisière", CROISIERE),
            (descendent, "descendent", DESCENTE),
        )
    )
    return (
        f'<div class="profil">{_toile(traits, legende)}<ul>{dits}</ul>'
        f'<p class="piste-sol">{entier(au_sol)} autres sont au sol</p></div>'
    )


# ---------------------------------------------------------------------------
# Les aéroports du jour : un avion dessiné, un avion présent
# ---------------------------------------------------------------------------
#: Au-delà, un aéroport n'a plus un avion par dessin : il en remplirait l'écran.
AVIONS_MAX = 90


def fois(mesure: float, normale: float) -> str:
    """De combien un aéroport s'écarte de son habitude, comme on le dit."""
    if normale <= 0:
        return "inhabituel"
    if mesure <= 0:
        return "aucun avion"
    rapport = mesure / normale
    if rapport >= 1.95:
        rond = rapport >= 9.95 or abs(rapport - round(rapport)) <= 0.05
        return f"{decimal(rapport, 0 if rond else 1)} fois plus"
    if rapport >= 1:
        return f"{100 * (rapport - 1):.0f}\u00a0% de plus"
    return f"{100 * (1 - rapport):.0f}\u00a0% de moins"


def _rang(mesure: float, normale: float) -> str:
    vus, habituels = round(mesure), round(normale)
    part = max(1, math.ceil(max(vus, habituels) / AVIONS_MAX))
    vus, habituels = round(vus / part), round(habituels / part)
    sens = "plus" if vus > habituels else "moins"
    commun = min(vus, habituels)
    dessins = "<i></i>" * commun + "".join(
        f'<i class="{sens}" style="--k:{k}"></i>' for k in range(abs(vus - habituels))
    )
    note = f"<small>un dessin pour {part} avions</small>" if part > 1 else ""
    return f'<span class="vol" aria-hidden="true">{dessins}{note}</span>'


def histoire(serie: pd.DataFrame) -> str:
    """Soixante jours d'un aéroport : ce qu'on y a vu, son habitude, ses écarts."""
    if len(serie) < 2:
        return ""
    vus = serie["presence_moyenne"].astype(float).tolist()
    normales = serie["presence_normale"].astype(float).ffill().bfill().fillna(0).tolist()
    haut = 1.1 * max(*vus, *normales, 1)
    n = len(vus) - 1

    def point(i: int, v: float) -> tuple[float, float]:
        return 1000 * i / n, 1000 * (1 - v / haut)

    courbe = [point(i, v) for i, v in enumerate(vus)]
    dessin = (
        f'<path d="{_ligne(courbe)}V1000H0Z" fill="#FF78A9" opacity=".18"/>'
        f'<path class="trait fin" d="{_ligne(point(i, v) for i, v in enumerate(normales))}" '
        'stroke="#B4C2CD" stroke-dasharray="3 5"/>'
        f'<path class="trait" d="{_ligne(courbe)}" stroke="#fff"/>'
    )
    ecarts = "".join(
        f'<i class="ecart-point" style="left:{x / 10:.1f}%;top:{y / 10:.1f}%"></i>'
        for (x, y), retenu in zip(courbe, serie["est_inhabituel"], strict=True)
        if retenu
    )
    cases = [
        (y, f"{decimal(v)} avions", f"le {jour_lisible(j)}")
        for (_, y), v, j in zip(courbe, vus, serie["jour"], strict=True)
    ]
    debut, fin = jour_lisible(serie["jour"].iloc[0]), jour_lisible(serie["jour"].iloc[-1])
    return (
        f'<div class="courbe histoire">{_toile(dessin, "Présence autour de l’aéroport, jour par jour")}'
        f"{ecarts}{_colonnes(cases)}</div>"
        f'<p class="bornes"><span>{debut}</span>'
        f"<span>en pointillé, son habitude ; en rose, les jours retenus</span><span>{fin}</span></p>"
    )


def escadrille(ligne, serie: pd.DataFrame, meteo: str = "", ouverte: bool = False) -> str:
    """Un aéroport du jour : une rangée d'avions, qui se déplie sur ses soixante jours."""
    mesure, normale = float(ligne.presence_moyenne), float(ligne.presence_normale)
    lieu = ", ".join(
        v for v in (texte(ligne.airport_municipality), texte(ligne.airport_iso_country)) if v
    )
    code = texte(ligne.airport_iata_code) if hasattr(ligne, "airport_iata_code") else ""
    detail = (
        f"Le {jour_lisible(ligne.jour)}, {decimal(mesure) if mesure > 0 else 'aucun'} "
        f"appareil{'s' if mesure >= 2 else ''} par relevé autour de l'aéroport, contre "
        f"{decimal(normale)} d'habitude."
    )
    if ligne.jours > 1:
        detail += f" Écart retenu {ligne.jours} jours sur sept."
    temps = f'<p class="meteo">{html.escape(meteo)}</p>' if meteo else ""
    verdict = getattr(ligne, "verdict", None)
    doute = ", non vérifié" if isinstance(verdict, str) and verdict != "confirme" else ""
    return (
        f'<details class="escadrille" name="escale"{" open" if ouverte else ""}><summary>'
        f"<b>{ville(ligne, code)}</b>"
        f"{_rang(mesure, normale)}"
        f'<span class="combien"><strong>{fois(mesure, normale)}</strong>'
        f"<span>{decimal(mesure)} au lieu de {decimal(normale)}{doute}</span></span></summary>"
        f'<div class="escale"><div><h3>{texte(ligne.airport_label, code)}</h3>'
        f'<p class="lieu">{lieu}{f" ({code})" if code else ""}</p><p>{detail}</p>{temps}</div>'
        f"<div>{histoire(serie)}</div></div></details>"
    )


# ---------------------------------------------------------------------------
# Carbone : l'écart à la moyenne, en traînées
# ---------------------------------------------------------------------------
def ecart_en_mots(indice: float) -> str:
    """Un indice de 86 se lit « −14 % » : c'est ce qu'il veut dire."""
    ecart = round(indice - 100)
    signe = "+" if ecart > 0 else "−" if ecart < 0 else ""
    return f"{signe}{abs(ecart)}\u00a0%"


def trainees(compagnies: pd.DataFrame, choisie: str | None = None) -> str:
    """Chaque compagnie, un avion : à gauche s'il émet moins que la moyenne, à droite sinon."""
    fort = max(float((compagnies["indice_efficacite"] - 100).abs().max()), 1.0)
    lignes = []
    for i, c in enumerate(compagnies.itertuples()):
        ecart = c.indice_efficacite - 100
        cote = "moins" if ecart < 0 else "plus"
        ici = " ici" if choisie is not None and c.airline_name == choisie else ""
        detail = (
            f"{c.g_co2_siege_km:.0f} g de CO₂ par siège-kilomètre, {entier(c.vols)} vols, "
            f"surtout en {texte(c.type_principal, 'type inconnu')}"
        )
        lignes.append(
            f'<li class="{cote}{ici}" style="--l:{100 * abs(ecart) / fort:.1f}%;--k:{i}" title="{detail}">'
            f'<span class="nom">{texte(c.airline_name, "Compagnie inconnue")}</span>'
            f'<span class="file"><i class="trace"></i><i class="av"></i>'
            f"<b>{ecart_en_mots(c.indice_efficacite)}</b></span></li>"
        )
    return (
        '<div class="trainees"><p aria-hidden="true"><span>moins de CO₂</span>'
        f"<span>plus de CO₂</span></p><ul>{''.join(lignes)}</ul></div>"
    )


def flottes(groupes: Sequence[tuple[str, str, float]]) -> str:
    """Trois familles de flottes, de part et d'autre de la moyenne."""
    fort = max([abs(g[2]) for g in groupes] + [4.0])
    lignes = "".join(
        f'<li class="{"moins" if ecart < 0 else "plus"}" style="--l:{100 * abs(ecart) / fort:.0f}%">'
        f'<b>{nom}</b><span class="note">{note}</span>'
        f'<span class="axe"><i></i><strong>{ecart_en_mots(100 + ecart)}</strong></span></li>'
        for nom, note, ecart in groupes
    )
    return f'<ul class="flottes">{lignes}</ul>'


# ---------------------------------------------------------------------------
# Coulisses : un bloc, un passage
# ---------------------------------------------------------------------------
#: Rang de l'empilement, du bas vers le haut : catégorie et classe CSS.
ISSUES = (
    ("réussi", "bon"),
    ("réussi, avec avertissements", "bon"),
    ("arrêté", "stop"),
    ("échec", "casse"),
)


def passages(par_jour: pd.DataFrame) -> str:
    """Une colonne par jour, un bloc par passage du pipeline."""
    fort = max(int(par_jour.sum(axis=1).max()), 1)
    colonnes = []
    for k, (jour, ligne) in enumerate(par_jour.iterrows()):
        blocs = "".join(
            f'<i class="{classe}" style="--n:{int(ligne.get(issue, 0))}"></i>'
            for issue, classe in ISSUES
            if int(ligne.get(issue, 0))
        )
        casses = int(ligne.get("échec", 0))
        colonnes.append(
            f'<li style="--k:{k}" title="{jour_lisible(jour)} : {int(ligne.sum())} passages, '
            f'{casses} en panne">{f"<b>{casses}</b>" if casses > 9 else ""}{blocs}'
            f"<span>{jour_lisible(jour)}</span></li>"
        )
    return f'<ol class="passages" style="--fort:{fort}">{"".join(colonnes)}</ol>'


# ---------------------------------------------------------------------------
# Les vignettes des portes
# ---------------------------------------------------------------------------
def mini_avions(mesure: float, normale: float) -> str:
    """Un avion par avion : en blanc l'habitude, en rose le surplus, en creux ce qui manque."""
    vus = min(round(mesure), 24)
    attendus = min(round(normale), 24)
    communs = min(attendus, vus)
    return (
        '<span class="mini-avions" aria-hidden="true">'
        + "<i></i>" * communs
        + '<i class="plus"></i>' * (vus - communs)
        + '<i class="moins"></i>' * (attendus - communs)
        + "</span>"
    )


def mini_courbe(vus: Sequence[float], prevus: Sequence[float]) -> str:
    if len(vus) < 2 or not len(prevus):
        return ""
    haut = 1.15 * max(*vus, *prevus)
    n = len(vus) + len(prevus) - 1
    points = [(1000 * i / n, 1000 * (1 - v / haut)) for i, v in enumerate([*vus, *prevus])]
    k = len(vus)
    dessin = (
        '<defs><linearGradient id="c" x2="0" y2="1"><stop stop-color="#FF78A9" stop-opacity=".34"/>'
        '<stop offset="1" stop-color="#FF78A9" stop-opacity="0"/></linearGradient></defs>'
        f'<path d="{_ligne(points)}V1000H0Z" fill="url(#c)"/>'
        f'<path class="trait" d="{_ligne(points[:k])}" stroke="#FF78A9"/>'
        f'<path class="trait" d="{_ligne(points[k - 1 :])}" stroke="#fff" '
        'stroke-dasharray="2 8" stroke-linecap="round"/>'
    )
    return _toile(dessin, classe="mini-courbe")


def mini_passages(par_jour: pd.DataFrame) -> str:
    if par_jour.empty:
        return ""
    fort = max(int(par_jour.sum(axis=1).max()), 1)
    pannes = par_jour["échec"] if "échec" in par_jour else [0] * len(par_jour)
    colonnes = "".join(
        f'<i style="--h:{100 * n / fort:.0f}%;--casse:{100 * casses / n if n else 0:.0f}%"></i>'
        for n, casses in zip(par_jour.sum(axis=1), pannes, strict=True)
    )
    return f'<span class="mini-passages" aria-hidden="true">{colonnes}</span>'
