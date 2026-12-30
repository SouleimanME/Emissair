"""La barre du site : son nom, ses pages, et la recherche.

Streamlit dessine sa propre navigation ; elle est masquée. La nôtre tient en
haut de chaque page, sur ordinateur comme sur téléphone, posée sur le ciel. Ses
liens cliquent sur ceux de Streamlit (`vues/pages.py` les
pose, invisibles) : on change de page sans recharger le site.

S'y ajoute une PALETTE (Ctrl K, Cmd K ou /) : une recherche sur les pages et
sur les avions du globe, pour qui préfère le clavier à la souris.

Le HTML est produit ici, sans Streamlit, pour être testé tel quel. Aucune
valeur venue des données n'y entre.
"""

from __future__ import annotations

import json

import client
import horizon

#: Le nom de la page d'accueil, qui porte le globe.
ACCUEIL = "Radar"

#: Chaque page : son chemin, son nom court dans la barre, et ce qu'on y trouve.
PAGES = {
    "Radar": ("./", "Radar", "Le globe des avions en vol, à tourner, filtrer et suivre"),
    "Aujourd'hui": (
        "aujourdhui",
        "Aujourd'hui",
        "Les aéroports qui sortent de l'ordinaire, et le journal du ciel",
    ),
    "Trafic": ("trafic", "Trafic", "La prévision à 24 heures, la carte à filtrer, les liaisons"),
    "Relief": (
        "relief",
        "Relief",
        "Le ciel en trois dimensions : les avions autour des pistes, les étages de croisière",
    ),
    "Carbone": ("carbone", "Carbone", "Qui émet le moins de CO₂, les flottes, la qualité de l'air"),
    "Copilote IA": (
        "copilote",
        "Copilote",
        "Posez une question en français : Claude écrit le SQL et répond",
    ),
    "Coulisses": ("coulisses", "Coulisses", "Le pipeline, ses contrôles, ses pannes"),
    "Données ouvertes": (
        "donnees",
        "Données",
        "Les tables republiables, à télécharger ou à interroger en SQL",
    ),
    "Architecture": ("architecture", "Architecture", "Du collecteur au site, le schéma complet"),
}

#: Celles de la barre ; les deux autres s'ouvrent depuis les Coulisses, le pied
#: de page et la palette.
EN_PIED = ("Données ouvertes", "Architecture")
MENU = tuple(nom for nom in PAGES if nom not in EN_PIED)

#: Où mènent les anciennes adresses « ?onglet= » : les onglets sont des pages.
ANCIENS_ONGLETS = {
    "Radar": "Trafic",
    "Carbone": "Carbone",
    "Journal": "Aujourd'hui",
    "Trafic": "Trafic",
    "Flotte": "Carbone",
    "Analyse": "Carbone",
    "Coulisses": "Coulisses",
}

#: Le dépôt du projet : la palette et le pied de page y mènent.
CODE_SOURCE = "https://github.com/SouleimanME/Emissair"


def lien_de_page(nom: str, contenu: str, classe: str = "") -> str:
    """Un lien vers une page du site ; `contenu` est du HTML déjà sûr."""
    habit = f' class="{classe}"' if classe else ""
    return f'<a href="{PAGES[nom][0]}" data-hall="page" data-cible="{nom}"{habit}>{contenu}</a>'


#: Où mène la fin de chaque page, et ce qu'elle promet. Le copilote n'en a
#: pas : sa conversation tient le bas de l'écran.
SUITES = {
    "Aujourd'hui": ("Trafic", "Et demain, combien d'avions\u00a0?"),
    "Trafic": ("Relief", "Et en trois dimensions, autour des pistes\u00a0?"),
    "Relief": ("Carbone", "Et qui émet le moins de CO<sub>2</sub>\u00a0?"),
    "Carbone": (
        "Copilote IA",
        "Une autre question\u00a0? <span class='uni'>Posez-la</span> en français",
    ),
    "Coulisses": ("Architecture", "Le schéma complet, du collecteur au site"),
    "Données ouvertes": ("Coulisses", "Comment ces données sont collectées"),
    "Architecture": ("Données ouvertes", "Les tables, à télécharger ou à interroger"),
}


def porte_suivante(page: str) -> str:
    """La fin de la descente : l'horizon, la piste, et la page où elle mène."""
    if page not in SUITES:
        return ""
    cible, promesse = SUITES[page]
    return lien_de_page(
        cible,
        f'<b>{promesse}</b><span class="bouton">Ouvrir {PAGES[cible][1]}</span>'
        f'<img alt="" src="{horizon.piste()}">',
        "suivante",
    )


def enseigne(page: str) -> str:
    """La barre du site, `page` étant celle à l'écran.

    L'accent du É est dessiné (une aile en montée), donc tu aux lecteurs
    d'écran, qui lisent le nom écrit dans `aria-label`.
    """
    # Une page rangée sous les Coulisses allume leur lien.
    allumee = page if page in MENU else "Coulisses"
    ici = {allumee: ' aria-current="page"'}
    liens = "".join(
        f'<a href="{PAGES[nom][0]}" data-hall="page" data-cible="{nom}" '
        f'data-voir="{PAGES[nom][2]}"{ici.get(nom, "")}>'
        f"{PAGES[nom][1]}</a>"
        for nom in MENU
    )
    return (
        f'<div class="enseigne p-{PAGES[page][0].strip("./") or "radar"}" data-page="{page}">'
        f'<a class="marque" href="./" data-hall="page" data-cible="{ACCUEIL}" '
        'aria-label="Émissair, accueil"><span aria-hidden="true"><i></i>Emissair</span></a>'
        f'<nav class="menu" aria-label="Pages">{liens}</nav>'
        '<a class="chercher" href="#" data-hall="palette" aria-label="Rechercher">'
        "<i></i><span>Rechercher</span><kbd data-touche>Ctrl K</kbd></a>"
        "</div>"
    )


#: Mots que la palette reconnaît en plus du nom et de la description : ceux
#: qu'un visiteur taperait sans connaître le nom de la page.
MOTS_CLES = {
    "Radar": "accueil globe avions ads-b",
    "Aujourd'hui": "recit resume journee ia journal ecarts inhabituel aeroports",
    "Trafic": "prevision aeroports liaisons routes jour nuit carte filtres positions",
    "Relief": "3d trois dimensions maquette avions approche pistes plan de descente "
    "atterrissage niveaux de vol altitude",
    "Carbone": "co2 emissions empreinte climat compagnies sobriete flotte age pollution no2 air "
    "hangar plan cote modele 3d types avions airbus boeing",
    "Copilote IA": "claude question sql chat ia",
    "Coulisses": "pipeline qualite tests derive monitoring collecte sante",
    "Données ouvertes": "telecharger csv parquet sql open data",
    "Architecture": "schema pipeline dbt duckdb r2 infrastructure",
}

#: Ce que la palette propose : les pages, et ce qu'on y trouve.
_RUBRIQUES = [
    {"nom": nom, "genre": "page", "chemin": chemin, "voir": voir}
    for nom, (chemin, _, voir) in PAGES.items()
]

#: Le script du hall, installé une seule fois par visite. Un écouteur sur le
#: document sert tous les liens `data-hall`, y compris ceux que Streamlit
#: redessine. Les textes entrent dans la palette par `textContent`, jamais
#: comme du HTML.
NAVIGATION_JS = (
    client.lire("hall.js")
    .replace("__RUBRIQUES__", json.dumps(_RUBRIQUES, ensure_ascii=False))
    .replace("__MOTS__", json.dumps(MOTS_CLES, ensure_ascii=False))
    .replace("__CODE__", CODE_SOURCE)
)
