"""Le style commun des graphiques Plotly : l'altitude d'un avion et les figures du copilote.

Les classements du site sont dessinés par `vues.dessins.classement`."""

from __future__ import annotations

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
    """Sans barre d'outils : elle recouvrait les légendes, et rien ici ne demande un lasso."""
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
    """Le thème du site sur une figure Plotly : textes de 13 px, nombres à la française."""
    axis = {
        "gridcolor": jetons()["grid"],
        "zerolinecolor": jetons()["line_strong"],
        "linecolor": jetons()["line_strong"],
        "tickfont": {"family": INSTRUMENT, "size": 13, "color": jetons()["muted"]},
        "title": {"font": {"family": INSTRUMENT, "size": 13, "color": jetons()["muted"]}},
        # « 10 000 », et jamais « 10k » ni « 5M ».
        "exponentformat": "none",
        "separatethousands": True,
        "automargin": True,
    }
    fig.update_layout(
        template=jetons()["plotly"],
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        colorway=palette(),
        font={"family": "Archivo, sans-serif", "color": jetons()["muted"], "size": 13},
        margin={"l": 8, "r": 8, "t": 14, "b": 6},
        xaxis=axis,
        yaxis=axis,
        legend={
            "bgcolor": "rgba(0,0,0,0)",
            "font": {"family": INSTRUMENT, "size": 13, "color": jetons()["muted"]},
        },
        hoverlabel={
            "bgcolor": jetons()["raised"],
            "bordercolor": jetons()["text"],
            "font": {"family": INSTRUMENT, "size": 13, "color": jetons()["text"]},
        },
        # Virgule decimale et espace des milliers, sur les axes et au survol.
        separators=", ",
    )
    dates_en_francais(fig)
    # Toucher au titre d'une figure qui n'en a pas y fait écrire « undefined ».
    if fig.layout.title.text:
        fig.update_layout(
            title_font={"family": "Archivo, sans-serif", "size": 16, "color": jetons()["text"]}
        )

    if height:
        fig.update_layout(height=int(height * 0.72) if is_handheld() else height)
    return fig


def graphique(figure, cle: str) -> None:
    """Affiche une figure. `cle` évite que deux figures identiques (le même avion
    suivi sur le globe et choisi sur la carte) se confondent pour Streamlit."""
    st.plotly_chart(figure, width="stretch", config=chart_config(), key=f"graphique_{cle}")


def theme_copilote() -> copilote.Theme:
    """Ce que la page du copilote emprunte au style."""
    return copilote.Theme(
        tokens=jetons(), style_fig=style_fig, chart_config=chart_config, palette=palette()
    )
