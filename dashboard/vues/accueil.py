"""L'accueil : le globe tient l'écran, et la page défile devant lui.

Une arrivée au-dessus de la ville du visiteur, puis quatre étapes qui font
jouer le globe : la journée, les liaisons, le carbone, un avion suivi
(`client/voyage.js` place la caméra). Dessous, cinq portes vers les autres
pages. Chaque chiffre vient de l'entrepôt, chaque phrase s'y accorde.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime

import duckdb
import pandas as pd
import streamlit as st

import couches
import hall
from socle.cadre import section, status_chip
from socle.entrepot import load
from socle.reglages import logger
from socle.texte import anciennete, decimal, moment_lisible
from vues import dessins
from vues.carbone import CATEGORIES_CARBONE, charger_indice_carbone, extremes_carbone
from vues.composition import Section, dernier_releve
from vues.dessins import PARIS, entier, texte
from vues.du_jour import charger_ecarts
from vues.globe import render_ciel
from vues.prevision import derniere_prevision
from vues.sante import passages_par_jour

#: Seuils de fraîcheur, calibrés sur le comportement observé et non sur la
#: cadence nominale : GitHub diffère fréquemment les tâches planifiées (écarts
#: mesurés entre 50 min et 3 h). Alerter dès la cadence nominale reviendrait à
#: alerter en permanence, donc à ne plus rien signaler.
NOMINAL_MAX_MINUTES = 150
DEGRADED_MAX_MINUTES = 420

#: Produit scalaire sous lequel deux liaisons sont sur des continents éloignés
#: (60 degrés d'arc). Le même que dans `client/voyage.js`.
LOIN = 0.5


def sans_faillir(calcul, defaut=None):
    """Un texte de l'accueil ne doit jamais emporter le globe avec lui."""
    try:
        return calcul()
    except duckdb.CatalogException:
        return defaut  # la table arrive avec la prochaine mise à jour
    except Exception:  # noqa: BLE001 - la page se lit sans ce chiffre
        logger.exception("Chiffre de l'accueil indisponible")
        return defaut


# ---------------------------------------------------------------------------
# Le voyage
# ---------------------------------------------------------------------------
def _vecteur(point: list[float]) -> tuple[float, float, float]:
    lat, lon = map(math.radians, point)
    return math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)


def _court(ville: str) -> str:
    return texte(ville).split(" (")[0]


def phrase_liaisons(routes: list[dict]) -> str:
    """La liaison la plus suivie, puis la première qui en est loin."""
    if not routes:
        return "Les vols vus de bout en bout, d'un aéroport à l'autre, sur les sept derniers jours."
    tete = routes[0]
    depart = _vecteur(tete["a"])
    loin = next(
        (
            r
            for r in routes
            if sum(x * y for x, y in zip(_vecteur(r["a"]), depart, strict=True)) < LOIN
        ),
        None,
    )
    phrase = (
        f"{_court(tete['de'])} et {_court(tete['vers'])} arrivent en tête : {entier(tete['vols'])} "
        "vols vus de bout en bout en sept jours."
    )
    if loin:
        phrase += f" Plus loin, {_court(loin['de'])} et {_court(loin['vers'])}, avec {entier(loin['vols'])}."
    return phrase


#: Les scènes de la visite guidée, dans l'ordre, et leur nom sur les repères.
SCENES = (
    ("temps", "24 heures"),
    ("routes", "Lignes"),
    ("carbone", "Carbone"),
    ("suivi", "Avions"),
)


def _lien_de_scene(scene: str, contenu: str, reste: str = "") -> str:
    return f'<a href="#" data-hall="scene" data-cible="{scene}"{reste}>{contenu}</a>'


def _suites(*liens: str) -> str:
    return f'<div class="suites">{"".join(liens)}</div>'


def _textes(routes: list[dict]) -> str:
    """Ce que dit chaque scène. Un seul texte à la fois : la visite choisit lequel."""
    textes = (
        (
            "temps",
            "Le trafic suit le soleil",
            "<p>Vingt-quatre heures passent sous vos yeux. Le ciel se vide quand l'Amérique dort, "
            "et se remplit dès qu'elle se lève.</p>"
            + _suites(
                _lien_de_scene("routes", "Suivant : les lignes", ' class="bouton"'),
                _lien_de_scene("temps", "Rejouer la journée", ' class="bouton creux"'),
            ),
        ),
        (
            "routes",
            "Les lignes les plus suivies",
            f"<p>{phrase_liaisons(routes)}</p>"
            + _suites(_lien_de_scene("carbone", "Suivant : le carbone", ' class="bouton"')),
        ),
        (
            "carbone",
            "Tous n'émettent pas autant",
            "<p>Chaque avion prend la couleur de sa compagnie, comparée aux autres à distance et "
            'catégorie égales.</p><ul class="codes"><li class="sobre">moins de CO₂ que la moyenne'
            '</li><li class="emetteur">plus de CO₂ que la moyenne</li></ul>'
            + _suites(
                _lien_de_scene("suivi", "Suivant : les avions", ' class="bouton"'),
                hall.lien_de_page("Carbone", "Voir le classement", "bouton creux"),
            ),
        ),
        (
            "suivi",
            "À vous de choisir un avion",
            "<p>Touchez-le, et sa fiche s'ouvre : compagnie, altitude, vitesse, et même la vue "
            "depuis son cockpit.</p>"
            + _lien_de_scene("libre", "Prendre les commandes du globe", ' class="bouton"'),
        ),
    )
    return "".join(
        f'<section class="dit" data-s="{scene}"><h2>{titre}</h2>{corps}</section>'
        for scene, titre, corps in textes
    )


def _reperes() -> str:
    """Les scènes d'un coup d'œil : on voit où l'on est, on va où l'on veut."""
    liens = "".join(
        _lien_de_scene(scene, f"<span>{nom}</span>", f' data-s="{scene}"') for scene, nom in SCENES
    )
    quitter = _lien_de_scene("libre", "<span>Quitter</span>", ' class="passer"')
    return f'<nav class="reperes" aria-label="La visite guidée">{liens}{quitter}</nav>'


def _acces() -> str:
    """Les pages dès le premier écran, chacune avec son chiffre du jour."""
    calculs = {
        "Aujourd'hui": _chiffre_du_jour,
        "Trafic": _chiffre_du_trafic,
        "Relief": lambda: "Les étages du ciel, en 3D",
        "Carbone": _chiffre_du_carbone,
        "Copilote IA": lambda: "Une question ? Il répond",
        "Coulisses": _chiffre_des_coulisses,
    }
    liens = "".join(
        hall.lien_de_page(
            page,
            f"<b>{hall.PAGES[page][1]}</b><span>{sans_faillir(calcul) or 'Ouvrir la page'}</span>",
        )
        for page, calcul in calculs.items()
    )
    return f'<nav class="acces" aria-label="Les pages du site">{liens}</nav>'


def _chiffre_du_jour() -> str | None:
    lus = charger_ecarts()
    n = 0 if lus is None else len(lus[0])
    return f"{n} aéroport{'s' * (n > 1)} inhabituel{'s' * (n > 1)}" if n else None


def _chiffre_du_trafic() -> str | None:
    lue = derniere_prevision()
    if lue is None:
        return None
    dernier = lue.points.iloc[-1]
    quand = quand_a_paris(dernier["heure"], datetime.now(UTC))
    return f"{entier(dernier['prevision'])} avions {quand[0].lower()}{quand[1:]}"


def _chiffre_du_carbone() -> str | None:
    indice = charger_indice_carbone()
    extremes = extremes_carbone(indice) if indice is not None else None
    return None if extremes is None else f"{len(extremes[1])} compagnies classées"


def _chiffre_des_coulisses() -> str | None:
    par_jour = passages_par_jour()
    if par_jour.empty:
        return None
    semaine = par_jour.tail(7)
    # Un passage réussi avec des avertissements reste réussi.
    bons = [colonne for colonne in semaine if colonne.startswith("réussi")]
    reussis, tous = int(semaine[bons].to_numpy().sum()), int(semaine.to_numpy().sum())
    return f"{reussis} passages réussis sur {tous}"


def render_voyage() -> None:
    """Le globe, et les étapes de la visite guidée."""
    en_vol = load(
        """
        select count(*) as n from marts.fct_aircraft_positions
        where snapshot_at = (select max(snapshot_at) from marts.fct_aircraft_positions)
          and not is_position_stale and not is_on_ground
        """
    )
    routes = sans_faillir(lambda: couches.charge_routes(load(couches.REQUETE_ROUTES)), [])
    with st.container(key="voyage"):
        # Suivre un avion ne recalcule que le globe.
        st.fragment(section)("Le globe", render_ciel, int(en_vol["n"].iloc[0]), dernier_releve())
        etapes = "".join(f'<div class="etape" data-s="{scene}"></div>' for scene, _ in SCENES)
        st.html(
            f'<div class="etapes"><div class="ecran">{_acces()}{_textes(routes)}{_reperes()}</div>'
            f'<div class="pas" aria-hidden="true">{etapes}</div></div>'
        )


# ---------------------------------------------------------------------------
# Le bilan et les portes
# ---------------------------------------------------------------------------
def _alerte_de_fraicheur(releve: pd.Timestamp) -> None:
    """Ne dit rien tant que la collecte est à l'heure."""
    age = (datetime.now(UTC) - releve.to_pydatetime()).total_seconds() / 60
    if age <= NOMINAL_MAX_MINUTES:
        return
    quand = moment_lisible(releve)
    if age <= DEGRADED_MAX_MINUTES:
        status_chip(
            "warn",
            f"<b>Collecte en retard.</b> Dernier relevé il y a {anciennete(age)}, le {quand}. "
            "GitHub Actions diffère souvent les tâches planifiées.",
        )
    else:
        status_chip(
            "err",
            f"<b>Collecte interrompue depuis {anciennete(age)}.</b> Les chiffres de ce site "
            f"datent du dernier relevé reçu, le {quand}.",
        )


def en_millions(n: float) -> str:
    return f"{entier(n / 1e6)} millions" if n >= 2e6 else entier(n)


def controles_du_dernier_passage() -> int | None:
    dernier = load(
        "select tests_ok + tests_avert as n from pipeline.passages "
        "where tests_ok is not null and issue = 'réussi' order by debut desc limit 1"
    )
    return int(dernier["n"].iloc[0]) if len(dernier) else None


def render_bilan() -> None:
    """Le projet en une phrase, en grand."""
    # Les cumuls viennent des tables agrégées, qui couvrent tout l'historique :
    # la table détaillée n'en garde que les derniers jours sur la démo.
    positions = load("select sum(position_count) as n from marts.fct_traffic_hourly")["n"].iloc[0]
    controles = sans_faillir(controles_du_dernier_passage)
    verifie = f"<b>{controles}</b> contrôles à chaque passage, " if controles else ""
    st.html(
        f'<div class="bilan"><p><b>{en_millions(float(positions or 0))}</b> de positions collectées, '
        f"{verifie}un ciel remis à jour <b>toutes les heures</b>.</p></div>"
    )
    with st.container(key="fraicheur"):
        _alerte_de_fraicheur(dernier_releve())


def _porte_du_jour() -> tuple[str, str]:
    lus = charger_ecarts()
    if lus is None or lus[0].empty:
        return "Le ciel suit son rythme habituel cette semaine", ""
    e = lus[0].iloc[0]
    ville = dessins.ville(e, "Un aéroport")
    vus, normale = float(e["presence_moyenne"]), float(e["presence_normale"])
    combien = dessins.fois(vus, normale)
    if combien == "aucun avion":
        titre = f"{ville} n'a vu aucun avion"
    elif "fois plus" in combien:
        titre = f"{ville} a vu {combien} d'avions que d'habitude"
    else:
        sens = "en plus" if vus > normale else "en moins"
        titre = f"{ville} a vu {combien.split(chr(160))[0]}\u00a0% d'avions {sens}"
    return titre, dessins.mini_avions(vus, normale)


def quand_a_paris(instant: pd.Timestamp, maintenant: datetime) -> str:
    """« Demain à 22 h » : le jour se dit par rapport à celui du visiteur parisien."""
    ici, la = instant.tz_convert(PARIS), maintenant.astimezone(PARIS)
    ecart = (ici.date() - la.date()).days
    jour = {0: "Aujourd'hui", 1: "Demain"}.get(ecart, f"Le {ici.day}/{ici.month}")
    return f"{jour} à {ici.hour} h"


def _porte_du_trafic() -> tuple[str, str]:
    lue = derniere_prevision()
    if lue is None:
        return "La journée du ciel, heure par heure", ""
    points, observe = lue.points, lue.observe
    dernier = points.iloc[-1]
    titre = (
        f"{quand_a_paris(dernier['heure'], datetime.now(UTC))}, "
        f"{entier(dernier['prevision'])} avions seront en vol"
    )
    return titre, dessins.mini_courbe(
        observe["en_vol"].tail(24).tolist(), points["prevision"].tolist()
    )


def _porte_du_carbone() -> tuple[str, str]:
    indice = charger_indice_carbone()
    extremes = extremes_carbone(indice) if indice is not None else None
    if extremes is None:
        return "Qui émet le moins de CO<sub>2</sub>, à distance égale", dessins.mini_trainees()
    categorie, ici = extremes
    rapport = 100 * (ici.iloc[-1]["indice_efficacite"] / ici.iloc[0]["indice_efficacite"] - 1)
    avions = CATEGORIES_CARBONE.get(categorie, categorie).lower()
    return (
        f"À distance égale, entre {avions}, une compagnie peut émettre {decimal(rapport, 0)}\u00a0% "
        "de CO<sub>2</sub> de plus qu'une autre",
        dessins.mini_trainees(),
    )


def _porte_des_coulisses() -> tuple[str, str]:
    return "Ce qui a marché, ce qui est tombé en panne", dessins.mini_passages(passages_par_jour())


def render_portes() -> None:
    """Cinq portes, chacune avec ce qu'on trouvera derrière."""
    # Une question longue à écrire : la porte du copilote la tape sous nos yeux.
    question = "Quelles compagnies ont le plus d'avions en vol ?"
    portes = (
        ("Aujourd'hui", "jour", "Les aéroports du jour", _porte_du_jour),
        ("Trafic", "trafic", "La prévision à 24 heures", _porte_du_trafic),
        ("Carbone", "carbone", "L'indice carbone", _porte_du_carbone),
        (
            "Copilote IA",
            "copilote",
            "Le copilote répond en français",
            lambda: (f'<span class="frappe" data-t="{question}">{question}</span>', ""),
        ),
        ("Coulisses", "coulisses", "Les coulisses du pipeline", _porte_des_coulisses),
    )
    liens = []
    for page, classe, theme, calcul in portes:
        titre, dessin = sans_faillir(calcul, (hall.PAGES[page][2], ""))
        liens.append(
            hall.lien_de_page(
                page,
                f'<span class="theme">{theme}</span><b>{titre}</b>{dessin}',
                f"porte d-{classe}",
            )
        )
    st.html(f'<nav class="portes" aria-label="Explorer le site">{"".join(liens)}</nav>')


SECTIONS = (
    Section("Le globe", render_voyage),
    Section("Le bilan", render_bilan),
    Section("Les portes", render_portes),
)
