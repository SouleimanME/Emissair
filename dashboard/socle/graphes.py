"""Le style commun des graphiques Plotly, et leur bouton « Expliquer »."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

import copilote
from socle.theme import is_handheld, jetons, palette

#: `style_fig` pose le gabarit du theme sur chaque figure : celui que Plotly
#: Express recopie d'abord etait du travail jete, la moitie de sa duree.
px.defaults.template = "none"

#: La fonte des instruments (voir `theme.css`) : graduations, légendes, infobulles.
INSTRUMENT = "B612, Archivo, sans-serif"


def chart_config() -> dict:
    """Options du rendu Plotly.

    La barre d'outils est retirée partout, et non plus seulement sur écran
    tactile. Ses boutons - zoom, lasso, capture d'écran - n'ont d'utilité sur
    aucun de ces graphes : ils servent à explorer une figure qu'on aurait
    produite pour soi. Ici les graphes sont des conclusions, pas des bacs à
    sable. Et flottant au-dessus du coin supérieur droit, elle recouvrait les
    légendes tout en annonçant la bibliothèque avant d'annoncer la donnée.
    """
    return {"displayModeBar": False, "responsive": True}


#: Plotly ecrit ses dates en anglais (« Oct 18 »), et Streamlit ne livre pas
#: sa traduction : des dates en chiffres, dans l'ordre francais, s'en passent.
DATES_FRANCAISES = [
    {"dtickrange": [None, 86_399_999], "value": "%H h\n%d/%m"},
    {"dtickrange": [86_400_000, "M1"], "value": "%d/%m\n%Y"},
    {"dtickrange": ["M1", None], "value": "%m/%Y"},
]


def dates_en_francais(fig) -> None:
    """Axe horizontal et infobulles en « 18/10 », quand l'axe porte des dates."""

    def est_une_date(valeurs) -> bool:
        if valeurs is None or len(valeurs) == 0:
            return False
        premiere = next((v for v in valeurs if not pd.isna(v)), None)
        return isinstance(premiere, date | np.datetime64)

    if not any(est_une_date(getattr(trace, "x", None)) for trace in fig.data):
        return
    if fig.layout.xaxis.tickformat or fig.layout.xaxis.type == "category":
        return
    fig.update_xaxes(tickformatstops=DATES_FRANCAISES, hoverformat="%d/%m/%Y %H:%M")


def style_fig(fig, height: int | None = None):
    """Applique le thème du tableau de bord à une figure Plotly.

    Choix de lisibilité plutôt que d'effet : grille discrète (elle guide sans
    concurrencer la donnée), graduations en B612, et infobulle blanche cerclée
    d'encre, comme une étiquette de carte.
    """
    axis = {
        "gridcolor": jetons()["grid"],
        "zerolinecolor": jetons()["line_strong"],
        "linecolor": jetons()["line_strong"],
        "tickfont": {"family": INSTRUMENT, "size": 11, "color": jetons()["muted"]},
        "title": {"font": {"family": INSTRUMENT, "size": 11, "color": jetons()["dim"]}},
    }
    fig.update_layout(
        template=jetons()["plotly"],
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        colorway=palette(),
        font={"family": "Archivo, sans-serif", "color": jetons()["muted"], "size": 12},
        margin={"l": 8, "r": 8, "t": 14, "b": 6},
        xaxis=axis,
        yaxis=axis,
        legend={
            "bgcolor": "rgba(0,0,0,0)",
            "font": {"family": INSTRUMENT, "size": 11, "color": jetons()["muted"]},
        },
        hoverlabel={
            "bgcolor": jetons()["raised"],
            "bordercolor": jetons()["text"],
            "font": {"family": INSTRUMENT, "size": 12, "color": jetons()["text"]},
        },
        # Virgule decimale et espace des milliers, sur les axes et au survol.
        separators=", ",
    )
    dates_en_francais(fig)
    # Le titre n'est stylé QUE s'il existe. Toucher au titre d'une figure qui
    # n'en a pas (via `title_font` ou `title={"text": None}`) fait afficher à
    # Plotly le littéral "undefined" au-dessus du graphe : côté JavaScript,
    # l'absence de texte est sérialisée en `undefined` puis rendue telle quelle.
    if fig.layout.title.text:
        fig.update_layout(
            title_font={"family": "Archivo, sans-serif", "size": 14, "color": jetons()["text"]}
        )

    if height:
        # Les hauteurs sont calibrees pour un écran large. Sur telephone,
        # les conserver telles quelles ferait de la page un couloir : chaque
        # graphe occuperait la moitié de l'écran, et il y en a huit.
        fig.update_layout(height=int(height * 0.72) if is_handheld() else height)
    return fig


def graphique(figure, cle: str, titre: str) -> None:
    """Un graphique, et sous lui le bouton « Expliquer ce graphique ».

    `cle` identifie le graphique (stable d'une page à l'autre) ; `titre` est
    ce que le modèle lit en premier. La lecture part des données de la figure
    elle-même : voir src/emissair/agent/lecture.py.
    """
    # Une clef explicite : sans elle, Streamlit en tire une du contenu, et deux
    # graphiques identiques (le meme avion suivi sur le globe ET choisi sur la
    # carte) faisaient echouer toute la section.
    st.plotly_chart(figure, width="stretch", config=chart_config(), key=f"graphique_{cle}")
    copilote.render_lecture(figure, cle, titre)


def barres(
    donnees: pd.DataFrame,
    valeur: str,
    nom: str,
    *,
    cle: str,
    titre: str,
    hauteur: int,
    couleur: str | Callable[[pd.Series], str] = "accent",
    legende: str = "",
    texte: str | None = None,
    unite: str = "",
    intitule: bool = False,
) -> None:
    """Un classement en barres horizontales, de la plus grande à la plus petite.

    `couleur` nomme un jeton du thème, ou le rend pour chaque ligne : c'est
    ainsi que la barre filtrée se repère. `texte` est la colonne écrite au bout
    des barres, suivie de `unite`. `intitule` pose le titre dans la figure,
    quand aucun titre de section ne la précède.
    """
    donnees = donnees.sort_values(valeur)
    figure = px.bar(
        donnees, x=valeur, y=nom, orientation="h", labels={valeur: legende, nom: ""}, text=texte
    )
    if callable(couleur):
        couleurs = [jetons()[couleur(ligne)] for _, ligne in donnees.iterrows()]
    else:
        couleurs = jetons()[couleur]
    figure.update_traces(marker={"color": couleurs, "opacity": 0.9})
    if texte:
        figure.update_traces(
            texttemplate=f"%{{text}}{unite}",
            textposition="outside",
            textfont={"color": jetons()["muted"], "family": INSTRUMENT},
            cliponaxis=False,
        )
    style_fig(figure, height=hauteur)
    if texte or intitule:
        haut, droite = 47 if intitule else 8, 70 if unite else 44 if texte else 8
        figure.update_layout(margin={"l": 8, "r": droite, "t": haut, "b": 6})
    if intitule:
        figure.update_layout(title={"text": titre, "y": 0.97})
    graphique(figure, cle, titre)


def theme_copilote() -> copilote.Theme:
    """Ce que les pages voisines (copilote, données ouvertes) empruntent au style."""
    return copilote.Theme(
        tokens=jetons(), style_fig=style_fig, chart_config=chart_config, palette=palette()
    )
