"""Composer une page de données : son contenu, son adresse, et la veille des données.

Chaque page vit dans un fragment : un réglage ne rejoue qu'elle, pas l'en-tête.
Aucune ne se redessine toute seule tant que ses données n'ont pas changé.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

import duckdb
import pandas as pd
import streamlit as st

import hall
import liens
from socle.cadre import section_autonome
from socle.chargement import Composition
from socle.entrepot import assurer_entrepot, gardien, load, version_des_donnees
from socle.reconstruction import schema_drift
from socle.reglages import logger
from socle.texte import moment_lisible
from vues.filtres import LIBELLES_FILTRES, active_filters
from vues.radar import carte_en_direct, lire_le_direct

#: Cadence à laquelle une page guette un nouvel entrepôt. La collecte est
#: horaire ; guetter ne coûte qu'un `stat` : rien n'est redessiné tant que les
#: données n'ont pas changé.
RAFRAICHISSEMENT_S = 60


class Section(NamedTuple):
    """Un morceau de page."""

    #: Son nom, dit pendant l'attente.
    titre: str
    rendu: Callable
    #: Son nom court dans le sommaire ; sans lui, elle n'y figure pas.
    court: str = ""


#: Les choix d'un visiteur. Streamlit oublie un réglage dès qu'il n'est plus à
#: l'écran : on les retient, pour retrouver chaque page comme on l'a laissée.
REGLAGES = (
    "source_carte",
    "categorie_carbone",
    "compagnie_situee",
    "carbone_tout",
    "journal_edition",
    "flotte_aeroport",
)


def dernier_releve() -> pd.Timestamp | None:
    """L'instant du dernier relevé, ou None quand l'entrepôt est vide."""
    fin = load("select max(snapshot_at) as fin from marts.fct_aircraft_positions").iloc[0]["fin"]
    return None if fin is None or pd.isna(fin) else fin


def composer(sections: tuple[Section, ...]) -> None:
    """Affiche une page de données, section par section, puis la tient à jour."""
    ouvrir_le_lien()
    st.fragment(_corps)(sections)
    # Après le corps, qui vient de noter la version qu'il affiche.
    st.session_state["rendu_complet"] = True
    st.fragment(run_every=RAFRAICHISSEMENT_S)(veiller_les_donnees)()


def _corps(sections: tuple[Section, ...]) -> None:
    # Si la reconstruction a échoué, l'entrepôt peut être à moitié à jour : un
    # message qui dit ce qui se passe vaut mieux qu'une trace d'exception.
    manquantes = schema_drift()
    if manquantes:
        st.warning(
            "L'entrepôt est en retard sur le code : "
            f"{', '.join(manquantes)} manque(nt). Une reconstruction complète "
            "est nécessaire ; elle se déclenche au prochain cycle."
        )
        st.session_state["version_affichee"] = None
        return

    # Notée AVANT de lire l'entrepôt : si un nouveau arrive pendant le rendu,
    # la veille verra la différence. Effacée en cas d'échec, elle fait retenter.
    st.session_state["version_affichee"] = version_des_donnees()
    for cle in REGLAGES:
        if cle in st.session_state:
            st.session_state[cle] = st.session_state[cle]
    if st.session_state.get("page_ouverte") != "Trafic":
        # La carte oublie sa sélection dès qu'elle quitte l'écran. Sans cela, au
        # retour, elle prendrait cet oubli pour un clic à côté et fermerait la fiche.
        st.session_state.pop("_clic_carte", None)
    try:
        if dernier_releve() is None:
            st.warning(
                "L'entrepôt ne contient aucun relevé. La collecte n'a pas encore "
                "abouti, ou la reconstruction depuis le lac a échoué."
            )
            return
        if direct_a_l_ecran():
            # OpenSky répond en une seconde ou deux : la lecture part avec la
            # page, et elle est souvent là quand vient le tour de la carte.
            lire_le_direct()
        # Le bandeau d'avancement ne sert qu'à la première page de la visite :
        # ensuite les caches répondent.
        premiere = not st.session_state.get("page_composee")
        dans_la_page = sommaire(sections)
        if dans_la_page:
            st.html(dans_la_page)
        with (
            Composition(len(sections), visible=premiere) as page,
            # Son nom donne à la feuille de style la grille de chaque page.
            st.container(key=f"page_{classe_de_page()}"),
        ):
            for i, (titre, rendu, _) in enumerate(sections):
                with st.container(key=f"partie_{i}"):
                    page.section(titre, section_autonome, titre, rendu)
        st.session_state["page_composee"] = True
        tenir_le_lien()
        finir_la_page()
    except duckdb.IOException:
        st.session_state["version_affichee"] = None
        st.info("Mise à jour de l'entrepôt en cours, affichage dans un instant.")
    except duckdb.BinderException as exc:
        st.session_state["version_affichee"] = None
        # Colonne absente malgré la vérification : le schéma a bougé entre les
        # deux. On le dit, on ne montre pas la trace.
        logger.warning("Schéma inattendu dans l'entrepôt : %s", exc)
        st.warning("Les données sont en cours de mise à niveau, affichage dans quelques minutes.")


def sommaire(sections: tuple[Section, ...]) -> str:
    """Le repère d'altitude : les parties de la page, du haut du ciel à la piste.

    `client/hall.js` y répond au clic, et fait descendre l'avion avec la page.
    """
    liens = "".join(
        f'<a href="#" data-hall="partie" data-cible="{i}">{section.court}</a>'
        for i, section in enumerate(sections)
        if section.court
    )
    if not liens:
        return ""
    return (
        f'<nav class="sommaire p-{classe_de_page()}" aria-label="Dans cette page">'
        f'<div class="parties">{liens}<i class="descente" aria-hidden="true"></i></div>'
        '<p class="altitude" aria-hidden="true"><b></b>au-dessus de la piste</p></nav>'
    )


def classe_de_page() -> str:
    """Le chemin de la page ouverte, sans ses signes : « radar » pour l'accueil."""
    page = st.session_state.get("page_ouverte") or hall.ACCUEIL
    return hall.PAGES[page][0].strip("./") or "radar"


def direct_a_l_ecran() -> bool:
    """La carte en direct est-elle sur la page que ce visiteur regarde ?"""
    return st.session_state.get("page_ouverte") == "Trafic" and carte_en_direct()


def veiller_les_donnees() -> None:
    """Chaque minute : ne relance la page que si ce qu'elle montre a vieilli.

    Ce fragment n'affiche rien. La page entière n'est relancée que dans deux
    cas : un nouvel entrepôt est en place (une fois par heure, au rythme de la
    collecte), ou la carte est en direct et une lecture plus récente que celle
    affichée est prête (toutes les `live.intervalle_s` secondes). Sinon le
    rejeu ne coûte qu'un `stat` de fichier.
    """
    gardien().passer()
    # Passage exécuté au sein du rendu complet de la page : celle-ci vient
    # d'être dessinée, rien à comparer. Relancer d'ici, quand le corps a
    # échoué, relancerait la page en boucle.
    if st.session_state.pop("rendu_complet", False):
        return
    try:
        # Ne bloque pas : sur R2, le téléchargement part en tâche de fond, et
        # c'est le passage suivant qui verra la nouvelle version.
        assurer_entrepot()
    except Exception as exc:  # noqa: BLE001 - l'affichage en place reste juste,
        # simplement moins frais ; le créneau suivant retentera.
        logger.warning("Rafraîchissement de l'entrepôt impossible : %s", exc)
        return
    if version_des_donnees() != st.session_state.get("version_affichee"):
        st.rerun()
    if direct_a_l_ecran():
        # Lance aussi, sans l'attendre, la lecture de la tranche qui commence.
        direct = lire_le_direct()
        if (
            direct is not None
            and direct.positions is not None
            and direct.lu_le != st.session_state.get("direct_affiche")
        ):
            st.rerun()


def ouvrir_le_lien() -> None:
    """Lit l'adresse, une seule fois par visite (voir `liens`)."""
    if "lien" in st.session_state:
        return
    lien = liens.lire(st.query_params)
    st.session_state["lien"] = lien
    if "avion" in lien:
        st.session_state["ciel_suivi"] = lien["avion"]


def tenir_le_lien() -> None:
    """L'adresse suit ce que la page montre : elle se copie et se partage."""
    page = st.session_state.get("page_ouverte")
    lien = st.session_state.get("lien") or {}
    filtres = {}
    if page == "Trafic":
        filtres = liens.decrire(active_filters(), LIBELLES_FILTRES)
        if not st.session_state.get("lien_filtres_poses"):
            # La carte n'a pas encore été dessinée : l'adresse garde sa demande.
            filtres = {cle: lien[cle] for cle in liens.FILTRES if cle in lien} | filtres
    pose = page == hall.ACCUEIL and bool(st.session_state.get("lien_avion_pose"))
    st.components.v2.component("lien_partageable", js=liens.JS)(
        key="lien_partageable",
        data={
            "globe": page == hall.ACCUEIL,
            "filtres": filtres,
            # Un avion en vol, c'est le globe qui l'annonce ; pas un avion posé.
            "avion": lien.get("avion") if pose else None,
        },
    )


def finir_la_page() -> None:
    """La page d'après, puis les sources."""
    st.html(hall.porte_suivante(st.session_state.get("page_ouverte", "")) + pied_de_page())


def pied_de_page() -> str:
    """D'où viennent les données, de quand elles datent, où lire le code."""
    vers = "".join(
        f'<a href="{hall.PAGES[nom][0]}" data-hall="page" data-cible="{nom}">{nom}</a>'
        for nom in hall.EN_PIED
    )
    return (
        '<footer class="pied">'
        '<div><p class="pied-titre">Sources</p><p>OpenSky Network (Schäfer et al., IPSN 2014), '
        "adsb.lol (ODbL), OurAirports, Open-Meteo, OpenFlights, EMEP/EEA (© EUROCONTROL).</p></div>"
        '<div><p class="pied-titre">Fraîcheur</p>'
        f"<p>Dernier relevé le {moment_lisible(dernier_releve())}.</p></div>"
        f'<div><p class="pied-titre">Projet</p><p>{vers}'
        f'<a href="{hall.CODE_SOURCE}" target="_blank" rel="noopener noreferrer">Code source</a>'
        "</p></div></footer>"
    )
