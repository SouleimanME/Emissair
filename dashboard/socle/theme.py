"""L'habillage de la page : jetons de couleur et feuille de style.

Un seul thème, le ciel du globe : chaque page descend de la stratosphère, en
haut, jusqu'à la piste, en bas. Il n'y a pas de version claire, pour que tout
le site se lise comme la suite de son premier écran."""

from __future__ import annotations

import streamlit as st

import client

#: Les couleurs du site. La feuille de style les reçoit en variables CSS ;
#: Plotly et deck.gl, qui ne voient pas ces variables, les lisent ici. Toute
#: modification doit se refléter dans `.streamlit/config.toml`, que Streamlit
#: lit avant que Python ne démarre. Chaque couleur de texte garde un contraste
#: d'au moins 4,5:1 jusqu'au bleu le plus clair du bas de page (#1D3B63).
TOKENS = {
    "bg": "#091322",
    "surface": "#10203A",
    "raised": "#13263F",
    "text": "#F1F4F6",
    "muted": "#B0BFCD",
    "dim": "#9FB0C0",
    "line": "#2A405B",
    "line_strong": "#4C6684",
    # Le rose des avions les plus hauts : la donnée, et l'élément actif.
    "accent": "#FF78A9",
    "accent_soft": "rgba(255,120,169,0.16)",
    # Le bleu : ce qu'un modèle a rédigé, et la série secondaire.
    "blue": "#8FBDF5",
    # Couleurs de statut : elles portent un sens, donc elles subsistent.
    "ok": "#6CC08F",
    "warn": "#E8B45C",
    "err": "#F2837A",
    # Hors de la feuille de style : grille des graphes, fond du code.
    "grid": "#22364F",
    "code_bg": "#13263F",
    "plotly": "plotly_dark",
    # Fond de carte, dessiné par deck.gl et Plotly à partir de Natural Earth
    # (voir `fond_de_carte`).
    "eau": "#060E1A",
    "terre": "#15273D",
    "cote": "#3A5A78",
    "frontiere": "#4E4A66",
    "canevas": "#13233A",
}

#: Les couleurs des séries, dans l'ordre : les deux encres de sens, puis des
#: teintes de carte (ocre du relief, vert des terrains, ardoise).
PALETTE = ["#FF78A9", "#8FBDF5", "#E8B45C", "#6CC08F", "#93A4B5", "#FFB8D0", "#C4DAF5"]


def couleurs_phases() -> dict[str, str]:
    """Une phase de vol = une couleur.

    La croisière, phase majoritaire, prend le rose : c'est elle qui dessine
    les couloirs aériens sur la carte. La montée est bleue et la descente ocre,
    deux teintes que distingue aussi un daltonisme rouge-vert.
    """
    return {
        "croisiere": PALETTE[0],
        "montee": PALETTE[1],
        "descente": PALETTE[2],
        "sol": PALETTE[4],
        "inconnu": "#5F7186",
    }


def rgb_phases() -> dict[str, tuple[int, ...]]:
    """Les mêmes teintes en RGB, pour deck.gl, qui ne lit pas l'hexadécimal."""
    return {phase: tuple(rgb(teinte)) for phase, teinte in couleurs_phases().items()}


#: L'ordre compte : la barre et les pages s'appuient sur les jetons du thème.
FEUILLES = ("theme.css", "hall.css", "chargement.css", "accueil.css", "rubriques.css")
THEME_CSS = "".join(map(client.lire, FEUILLES))

#: Fragments d'agent utilisateur des terminaux tenus en main.
HANDHELD_HINTS = ("android", "iphone", "ipod", "ipad", "windows phone", "mobile")


def is_handheld() -> bool:
    """Vrai si la page est servie à un telephone ou une tablette.

    La mise en forme se règle en CSS, mais deux choses ne s'y pretent pas :
    le zoom initial de la carte et sa hauteur sont des valeurs passées a
    deck.gl, pas des propriétés de style. L'agent utilisateur est une
    approximation - il se falsifie et se trompe sur les cas limites - mais
    l'erreur reste sans conséquence : au pire, un cadrage un peu large.
    """
    try:
        agent = (st.context.headers.get("User-Agent") or "").lower()
    except Exception:  # noqa: BLE001 - hors contexte de requête
        return False
    return any(hint in agent for hint in HANDHELD_HINTS)


def _feuille_de_style() -> str:
    """Les feuilles du site, précédées des couleurs de `TOKENS` en variables."""
    noms = {
        "bg": "bg", "surface": "surface", "raised": "raised", "ink": "text", "text": "text",
        "muted": "muted", "dim": "dim", "accent": "accent", "accent-soft": "accent_soft",
        "ai": "blue", "ok": "ok", "warn": "warn", "err": "err", "code-bg": "code_bg",
        "eau": "eau",
    }  # fmt: skip
    encres = "".join(f"--{nom}:{TOKENS[cle]};" for nom, cle in noms.items())
    cache = ".st-key-theme_du_site,.st-key-hall_navigation,.st-key-lien_partageable,.st-key-haut{display:none}"
    # Une feuille ne s'importe qu'en tête : les variables viennent après elle.
    return f"{THEME_CSS}:root{{{encres}}}{cache}"


def rgb(teinte: str) -> list[int]:
    return [int(teinte[i : i + 2], 16) for i in (1, 3, 5)]


def poser_le_theme() -> None:
    """Installe la feuille de style.

    Elle est portée par un composant, premier élément de la page, et non par un
    `st.markdown` : Streamlit ne dessine un texte qu'après avoir chargé 430 Ko
    de modules. La page s'affichait d'abord sans style, le globe haut de zéro
    pixel, puis tout sautait d'un écran.
    """
    st.components.v2.component("theme_du_site", css=_feuille_de_style(), isolate_styles=False)(
        key="theme_du_site"
    )
