"""La page Trafic : la journée moyenne, les phases de vol, les classements et les liaisons."""

from __future__ import annotations

import html

import duckdb
import pandas as pd
import plotly.express as px
import streamlit as st

import pays
from emissair import vols
from socle.entrepot import load
from socle.graphes import barres, graphique, style_fig
from socle.reglages import SCHEDULE_MINUTES
from socle.texte import nombre
from socle.theme import jetons
from vues import dessins
from vues.filtres import active_filters


def render_snapshot_series() -> None:
    """Trafic relevé par relevé : la granularité réelle de la collecte."""
    # -- Série par snapshot ------------------------------------------------
    st.subheader("Trafic relevé par relevé")

    per_snapshot = load(
        """
        select
            snapshot_at,
            count(*)                                                       as positions,
            count(distinct aircraft_icao24)                                as aeronefs,
            count(distinct case when is_on_ground then aircraft_icao24 end) as au_sol
        from marts.fct_aircraft_positions
        group by snapshot_at
        order by snapshot_at
        """
    )

    if len(per_snapshot) < 2:
        st.info(
            "Un seul relevé pour l'instant. La courbe apparaît dès le "
            f"deuxième, soit environ {SCHEDULE_MINUTES} min après le premier.",
        )
    else:
        # px.line nomme les traces d'après les COLONNES : `labels` ne les
        # renomme pas. On renomme donc les colonnes, sur une copie qui ne
        # sert qu'à l'affichage.
        courbe = per_snapshot.rename(columns={"aeronefs": "tous appareils", "au_sol": "au sol"})
        series = px.line(
            courbe,
            x="snapshot_at",
            y=["tous appareils", "au sol"],
            markers=True,
            labels={
                "snapshot_at": "Instant du relevé (UTC)",
                "value": "Aéronefs",
                "variable": "",
            },
            color_discrete_map={"tous appareils": jetons()["accent"], "au sol": jetons()["dim"]},
        )
        series.update_traces(
            line={"width": 2.6},
            hovertemplate="<b>%{y:.0f}</b> %{fullData.name}<extra></extra>",
        )
        style_fig(series, height=340)
        series.update_layout(legend={"orientation": "h", "y": 1.14, "x": 0}, hovermode="x unified")
        # Pas de "spike" vertical : `hovermode="x unified"` désigne déjà le
        # relevé survolé et en affiche les valeurs. Une barre en plus est
        # redondante, et Plotly la dessine large et opaque.
        series.update_xaxes(showspikes=False)
        graphique(series, "trafic_par_releve", "Trafic relevé par relevé")
        st.caption(
            f"{len(per_snapshot)} relevés. Chaque point est une exécution du "
            "pipeline : la granularité réelle de la collecte."
        )


def render_rankings() -> None:
    """Classements par pays d'immatriculation et par aéroport."""
    countries_column, airports_column = st.columns(2)

    with countries_column:
        st.subheader("Pays d'immatriculation")
        countries = load(
            """
            select origin_country, sum(position_count) as positions
            from marts.fct_traffic_hourly
            group by origin_country
            order by positions desc, origin_country
            limit 12
            """
        )
        selected_country = pays.en_francais(active_filters().get("origin_country"))
        countries["origin_country"] = countries["origin_country"].map(pays.en_francais)
        # La barre filtrée change de couleur : le filtre actif se repère d'un
        # coup d'œil sur le graphe, sans lire le bandeau.
        barres(
            countries,
            "positions",
            "origin_country",
            cle="pays_immatriculation",
            titre="Pays d'immatriculation",
            hauteur=420,
            couleur=lambda ligne: (
                "text" if ligne["origin_country"] == selected_country else "accent"
            ),
            legende="Positions",
        )

    with airports_column:
        st.subheader("Aéroports les plus actifs")
        airports = load(
            """
            select
                airport_label                   as aeroport,
                airport_municipality            as ville,
                sum(distinct_aircraft)          as aeronefs,
                sum(descending_aircraft)        as en_approche,
                sum(climbing_aircraft)          as en_montee,
                round(avg(avg_distance_km), 2)  as distance_moy_km
            from marts.fct_airport_activity
            group by airport_label, airport_municipality
            order by aeronefs desc, airport_label
            limit 15
            """
        )
        # Les en-tetes viennent des alias SQL : on les renomme pour
        # l'affichage plutôt que d'accentuer la requête, dont les noms de
        # colonnes servent aussi de clés côté Python.
        st.dataframe(
            airports.rename(
                columns={
                    "aeroport": "Aéroport",
                    "ville": "Ville",
                    "aeronefs": "Aéronefs",
                    "en_approche": "En approche",
                    "en_montee": "En montée",
                    "distance_moy_km": "Distance moy. (km)",
                }
            ),
            width="stretch",
            hide_index=True,
            height=420,
        )
        st.caption(
            "Les colonnes *en approche* et *en montée* sont inférées du taux "
            "de montée : ADS-B ne publie pas de plan de vol."
        )


#: Liaisons listees, et fenetre : celle que garde l'entrepot de service.
LIAISONS_MAX = 12

LIAISONS_JOURS = 7


def render_liaisons() -> None:
    """Les liaisons les plus frequentees, d'apres les vols reconstitues."""
    st.subheader("Liaisons les plus fréquentées")
    try:
        bilan = load(
            """
            select count(*) as vols,
                   count(*) filter (where statut = 'complet') as complets
            from marts.fct_flights
            where first_seen >= (select max(last_seen) from marts.fct_flights) - to_days(?)
            """,
            (LIAISONS_JOURS,),
        )
    except duckdb.CatalogException:
        st.caption("Les vols reconstitués arrivent avec la prochaine mise à jour de l'entrepôt.")
        return

    liaisons = load(
        """
        select
            vol.departure_iata                         as depart,
            vol.arrival_iata                           as arrivee,
            any_value(depart.municipality)             as ville_depart,
            any_value(arrivee.municipality)            as ville_arrivee,
            count(*)                                   as vols,
            count(distinct vol.aircraft_icao24)        as appareils,
            median(vol.duree_estimee_min)              as duree_min,
            any_value(vol.distance_km)                 as distance_km
        from marts.fct_flights as vol
        left join marts.dim_airport as depart on depart.airport_id = vol.departure_airport_id
        left join marts.dim_airport as arrivee on arrivee.airport_id = vol.arrival_airport_id
        where vol.statut = 'complet'
          and vol.departure_iata is not null
          and vol.arrival_iata is not null
          and vol.first_seen >= (select max(last_seen) from marts.fct_flights) - to_days(?)
        group by vol.departure_iata, vol.arrival_iata
        order by vols desc, depart, arrivee
        limit ?
        """,
        (LIAISONS_JOURS, LIAISONS_MAX),
    )
    if liaisons.empty:
        st.caption("Aucune liaison complète sur la période.")
        return

    plus_haut = int(liaisons["vols"].max())
    lignes = []
    for _, liaison in liaisons.iterrows():
        villes = " – ".join(
            html.escape(str(v))
            for v in (liaison["ville_depart"], liaison["ville_arrivee"])
            if not pd.isna(v)
        )
        duree = vols.duree(liaison["duree_min"]) or "-"
        largeur = 100 * int(liaison["vols"]) / plus_haut
        lignes.append(
            f"<tr><td class='etape'>{html.escape(liaison['depart'])} → {html.escape(liaison['arrivee'])}</td>"
            f"<td class='villes'>{villes}</td>"
            f"<td class='barre'><span style='width:{largeur:.0f}%'></span></td>"
            f"<td class='nombre'>{nombre(liaison['vols'])} vols</td>"
            f"<td class='nombre'>{html.escape(duree)}</td></tr>"
        )
    st.markdown(f"<table class='liaisons'>{''.join(lignes)}</table>", unsafe_allow_html=True)

    total, complets = int(bilan["vols"].iloc[0]), int(bilan["complets"].iloc[0])
    st.caption(
        f"{nombre(total)} vols reconstitués sur les {LIAISONS_JOURS} derniers jours, dont "
        f"{nombre(complets)} ({round(100 * complets / total) if total else 0} %) avec départ "
        "et arrivée identifiés. Un relevé toutes les demi-heures environ ne surprend pas "
        "chaque avion près d'un aéroport : ce classement compte les vols *observés* de bout "
        "en bout, et favorise les régions bien couvertes (Australie, Amérique du Nord, "
        "Europe). La durée est la médiane, du milieu de la fourchette de décollage au "
        "milieu de celle d'atterrissage."
    )


#: Jours de la journée moyenne : assez pour lisser, sans mélanger les saisons.
JOURNEE_JOURS = 30


def render_journee() -> None:
    """Une journée moyenne, à l'heure de Paris, sous le ciel de Paris."""
    try:
        observe = load(
            "select heure, en_vol from prevision.observe "
            "where heure > (select max(heure) from prevision.observe) - to_days(?)",
            (JOURNEE_JOURS,),
        )
    except duckdb.CatalogException:
        return
    if observe.empty:
        return
    ici = observe["heure"].dt.tz_convert(dessins.PARIS)
    par_heure = observe.groupby(ici.dt.hour)["en_vol"].mean().reindex(range(24))
    if par_heure.isna().any():
        return
    creux, pic = int(par_heure.idxmin()), int(par_heure.idxmax())
    st.html(
        f"""
        <section><h2>Le moins d'avions à {creux} h, le plus à {pic} h</h2>
        <p class="doux">Une journée moyenne sur les {JOURNEE_JOURS} derniers jours, à l'heure de
        Paris. L'Amérique du Nord pèse le plus lourd dans ces relevés : quand il est midi à New
        York, il est 18 h à Paris.</p>
        {dessins.journee_moyenne(par_heure.tolist(), ici.max())}</section>
        """
    )


def render_profil() -> None:
    """Où en sont les avions de leur vol, au dernier relevé."""
    phases = load(
        """
        select flight_phase as phase, count(*) as n from marts.fct_aircraft_positions
        where snapshot_at = (select max(snapshot_at) from marts.fct_aircraft_positions)
          and not is_position_stale
        group by 1
        """
    ).set_index("phase")["n"]
    n = {p: int(phases.get(p, 0)) for p in ("montee", "croisiere", "descente", "sol")}
    en_vol = n["montee"] + n["croisiere"] + n["descente"]
    if not en_vol:
        return
    part = round(10 * n["croisiere"] / en_vol)
    st.html(
        f"<section><h2>{NOMBRES[part]} avions sur dix sont en croisière</h2>"
        '<p class="doux">Au dernier relevé. Plus le trait est épais, plus il y a d\'avions à ce '
        "moment de leur vol.</p>"
        f"{dessins.profil(n['montee'], n['croisiere'], n['descente'], n['sol'])}</section>"
    )


NOMBRES = ("Zéro", "Un", "Deux", "Trois", "Quatre", "Cinq", "Six", "Sept", "Huit", "Neuf", "Dix")
