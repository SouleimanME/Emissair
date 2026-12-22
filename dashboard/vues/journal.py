"""Le journal du ciel : la lecture quotidienne, vérifiée chiffre par chiffre."""

from __future__ import annotations

import json

import duckdb
import pandas as pd
import streamlit as st

from emissair import edition
from socle.entrepot import load

#: Editions proposees dans le selecteur : deux mois d'archive.
JOURNAL_ARCHIVE_MAX = 60


def render_journal() -> None:
    """Le Journal du ciel : une edition par journee, redigee par la collecte.

    Rien n'est redige ici : la page ne fait que lire `journal.editions`,
    copiee dans l'entrepot de service a chaque publication. Aucune visite
    ne declenche d'appel au modele.
    """
    try:
        editions = load(
            "select jour, edition from journal.editions order by jour desc limit ?",
            (JOURNAL_ARCHIVE_MAX,),
        )
    except duckdb.CatalogException:
        editions = pd.DataFrame()
    if editions.empty:
        st.html('<p class="doux">Le premier numéro paraîtra demain.</p>')
        return

    jours = [pd.Timestamp(j).date() for j in editions["jour"]]
    rang = st.selectbox(
        "Édition",
        options=range(len(jours)),
        format_func=lambda i: edition.jour_lisible(jours[i]).capitalize(),
        key="journal_edition",
    )
    st.markdown(
        edition.edition_html(json.loads(editions["edition"].iloc[rang])),
        unsafe_allow_html=True,
    )
