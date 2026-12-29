"""Les pages du site, et le passage de l'une à l'autre."""

from __future__ import annotations

import streamlit as st

import copilote
import donnees
import hall
import liens
from socle.graphes import theme_copilote
from socle.reglages import SETTINGS
from vues import accueil, rubriques
from vues.architecture import page_architecture
from vues.composition import composer, finir_la_page, ouvrir_le_lien

ENTREPOT, PROJET_DBT = SETTINGS.resolved_duckdb_path, SETTINGS.dbt_project_dir


def _vers_globe(cibles: dict) -> None:
    """Une réponse du copilote montrée sur le globe de l'accueil."""
    st.session_state["ciel_surligne"] = cibles
    st.switch_page(_declarer()[hall.ACCUEIL])


def page_accueil() -> None:
    composer(accueil.SECTIONS)


def page_aujourdhui() -> None:
    composer(rubriques.AUJOURDHUI)


def page_trafic() -> None:
    composer(rubriques.TRAFIC)


def page_relief() -> None:
    composer(rubriques.RELIEF)


def page_carbone() -> None:
    composer(rubriques.CARBONE)


def page_coulisses() -> None:
    composer(rubriques.COULISSES)


def page_copilote() -> None:
    copilote.page_copilot(ENTREPOT, PROJET_DBT, theme_copilote(), vers_globe=_vers_globe)


def page_schema() -> None:
    page_architecture()
    finir_la_page()


def page_donnees() -> None:
    donnees.page_donnees(ENTREPOT, PROJET_DBT)
    finir_la_page()


#: La fonction qui dessine chaque page de `hall.PAGES`.
RENDUS = {
    "Radar": page_accueil,
    "Aujourd'hui": page_aujourdhui,
    "Trafic": page_trafic,
    "Relief": page_relief,
    "Carbone": page_carbone,
    "Copilote IA": page_copilote,
    "Coulisses": page_coulisses,
    "Données ouvertes": page_donnees,
    "Architecture": page_schema,
}


def _declarer() -> dict[str, st.Page]:
    return {
        nom: st.Page(rendu, title=nom, default=True)
        if nom == hall.ACCUEIL
        else st.Page(rendu, title=nom, url_path=hall.PAGES[nom][0])
        for nom, rendu in RENDUS.items()
    }


def page_du_lien(lien: dict[str, str]) -> str | None:
    """La page que demande une adresse d'avant : les onglets en sont devenus."""
    onglet = liens.retrouver(lien.get("onglet"), hall.ANCIENS_ONGLETS)
    if onglet is not None:
        return hall.ANCIENS_ONGLETS[onglet]
    if any(cle in lien for cle in liens.FILTRES):
        return "Trafic"  # les filtres se voient sur la carte
    return None


def naviguer() -> None:
    """Déclare les pages et affiche celle que demande l'adresse."""
    declarees = _declarer()
    page = st.navigation(list(declarees.values()), position="hidden")

    premiere_visite = "lien" not in st.session_state
    ouvrir_le_lien()
    if premiere_visite and page.title == hall.ACCUEIL:
        demandee = page_du_lien(st.session_state["lien"])
        if demandee:
            st.switch_page(declarees[demandee])

    st.session_state["page_ouverte"] = page.title
    st.html(hall.enseigne(page.title))
    st.components.v2.component("hall_navigation", js=hall.NAVIGATION_JS)(key="hall_navigation")
    # Les vrais liens de Streamlit, invisibles : la barre et les portes cliquent
    # dessus, et la page change sans recharger le site.
    with st.container(key="passerelle"):
        for nom, declaree in declarees.items():
            st.page_link(declaree, label=nom)
    page.run()
