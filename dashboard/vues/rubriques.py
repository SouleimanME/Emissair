"""Les quatre pages de données : ce que chacune montre, et dans quel ordre.

La première section d'une page est son champ de couleur : la question et sa
réponse, d'un coup d'œil. Dessous, ce qui l'explique, puis le détail.
"""

from __future__ import annotations

import streamlit as st

import copilote
import hall
from socle.entrepot import load
from socle.reglages import SETTINGS
from vues.accueil import controles_du_dernier_passage, en_millions, sans_faillir
from vues.air import render_air_quality
from vues.carbone import render_carbone
from vues.composition import Section, dernier_releve
from vues.du_jour import render_aeroports_du_jour
from vues.flotte import render_fleet
from vues.journal import render_journal
from vues.methode import render_method
from vues.modele import render_collection_footprint, render_model_drift
from vues.prevision import render_fiabilite, render_prevision
from vues.radar import render_radar
from vues.sante import (
    render_collection_punctuality,
    render_coverage,
    render_passages,
    render_pipeline_health,
    render_signal_section,
)
from vues.trafic import (
    render_journee,
    render_liaisons,
    render_profil,
    render_rankings,
    render_snapshot_series,
)


def render_lecture() -> None:
    """La lecture du relevé par Claude : une rédaction par relevé, partagée par tous."""
    copilote.render_briefing(SETTINGS.resolved_duckdb_path, f"{dernier_releve():%d/%m %H:%M}")


def render_chaine() -> None:
    """D'une antenne à cette page : les étapes du pipeline, avec leurs vrais chiffres."""
    positions = float(
        load("select sum(position_count) as n from marts.fct_traffic_hourly")["n"].iloc[0] or 0
    )
    duree = sans_faillir(
        lambda: load(
            "select median(duree_s) / 60 as m from pipeline.passages where issue = 'réussi'"
        )["m"].iloc[0]
    )
    controles = sans_faillir(controles_du_dernier_passage)
    titre = (
        f"D'une antenne à cette page en {round(duree)} minutes"
        if duree and duree >= 1.5
        else "D'une antenne à cette page"
    )
    etapes = (
        ("5 sources", "OpenSky, adsb.lol, OurAirports, Open-Météo et OpenFlights"),
        (en_millions(positions), "de positions dans un lac Parquet immuable, sur Cloudflare R2"),
        (
            f"{controles} contrôles" if controles else "dbt",
            "dbt sur DuckDB, avant toute publication",
        ),
        ("1 fichier", "L'entrepôt est publié d'un bloc, jamais à moitié écrit"),
        ("3 lecteurs", "Ce site, le copilote et un serveur MCP pour Claude"),
    )
    suite = "".join(f"<li><b>{chiffre}</b><p>{dit}</p></li>" for chiffre, dit in etapes)
    portes = "".join(
        hall.lien_de_page(nom, f"<b>{nom}</b><span>{hall.PAGES[nom][2]}</span>")
        for nom in hall.EN_PIED
    )
    st.html(
        f'<section><h2>{titre}</h2><ol class="chaine">{suite}</ol>'
        f'<nav class="annexes" aria-label="En savoir plus">{portes}</nav></section>'
    )


AUJOURDHUI = (
    Section("Les aéroports du jour", render_aeroports_du_jour, "Aéroports"),
    Section("Le journal du ciel", render_journal, "Journal"),
    Section("La lecture du relevé", render_lecture, "Lecture du relevé"),
)
TRAFIC = (
    Section("La prévision à 24 heures", render_prevision, "Prévision"),
    Section("La journée moyenne", render_journee, "Journée type"),
    Section("Les phases de vol", render_profil, "Phases de vol"),
    Section("La fiabilité de la prévision", render_fiabilite, "Fiabilité"),
    Section("La carte", render_radar, "Carte"),
    Section("Les liaisons", render_liaisons, "Liaisons"),
    Section("Les classements", render_rankings, "Classements"),
)
CARBONE = (
    Section("L'indice carbone", render_carbone, "Indice carbone"),
    Section("La flotte", render_fleet, "Compagnies et flottes"),
    Section("La qualité de l'air", render_air_quality, "Qualité de l'air"),
)
COULISSES = (
    Section("Les passages du pipeline", render_passages, "Passages"),
    Section("La chaîne", render_chaine, "Chaîne"),
    Section("La santé du pipeline", render_pipeline_health, "Santé"),
    Section("La ponctualité de la collecte", render_collection_punctuality, "Ponctualité"),
    Section("Les relevés", render_snapshot_series, "Relevés"),
    Section("Le signal et les détresses", render_signal_section, "Signal"),
    Section("La couverture du réseau", render_coverage, "Couverture"),
    Section("L'empreinte de collecte", render_collection_footprint, "Empreinte"),
    Section("La dérive du modèle", render_model_drift, "Dérive"),
    Section("La méthode", render_method, "Méthode"),
)
