"""Les briques de mise en page : section isolée, étiquette d'état, choix."""

from __future__ import annotations

import duckdb
import streamlit as st

from socle.reglages import logger


def section(titre: str, rendu, *args, **kwargs) -> bool:
    """Rend une section ; si elle échoue, elle le dit et le reste de la page continue.

    Sans cela, Streamlit remplace toute la page par une erreur.
    """
    try:
        rendu(*args, **kwargs)
        return True
    except duckdb.IOException:
        # Une autre session réécrit l'entrepôt : une seconde à attendre.
        st.info(f"« {titre} » : entrepôt en cours de mise à jour, réessayer dans un instant.")
    except Exception as exc:  # noqa: BLE001 - le reste de la page doit s'afficher
        # La trace reste au journal du serveur : elle donnerait chemins, versions
        # et requêtes à qui voudrait sonder l'application.
        st.warning(f"Section « {titre} » indisponible : {type(exc).__name__}.")
        logger.exception("Section %s en echec", titre)
    return False


def section_autonome(titre: str, rendu, *args) -> None:
    """Une section qui se rejoue seule : ses réglages ne recalculent qu'elle.

    L'isolement est DANS le fragment : une erreur y est dite de la même façon
    au premier rendu et aux suivants.
    """
    st.fragment(section)(titre, rendu, *args)


def status_chip(level: str, text: str) -> None:
    st.markdown(
        f'<div class="hud-status {level}"><span class="dot"></span>{text}</div>',
        unsafe_allow_html=True,
    )


def choix_obligatoire(libelle: str, options: dict[str, str], key: str, **reglages) -> str:
    """Un choix segmenté dont une option reste toujours active.

    Recliquer l'option active la désélectionnait : plus rien n'était allumé,
    alors que la page continuait d'afficher la première. Le clic est annulé.
    """
    valeurs = list(options)
    memoire = f"_{key}_choisi"

    def garder() -> None:
        if st.session_state.get(key) is None:
            st.session_state[key] = st.session_state.get(memoire, valeurs[0])

    if st.session_state.get(key) not in valeurs:
        st.session_state[key] = valeurs[0]
    choix = st.segmented_control(
        libelle, options=valeurs, format_func=options.get, key=key, on_change=garder, **reglages
    )
    choix = choix if choix in valeurs else valeurs[0]
    st.session_state[memoire] = choix
    return choix
