"""La page Trafic : la journée moyenne, les phases de vol, les classements et les liaisons."""

from __future__ import annotations

import duckdb
import pandas as pd
import streamlit as st

import couches
import pays
from emissair import vols
from socle.entrepot import load
from socle.texte import nombre, pourcent
from vues import dessins
from vues.dessins import Barre
from vues.filtres import active_filters
from vues.reseau import reseau

#: Lignes d'un classement, et sa fenêtre : celle que garde l'entrepôt de service.
CLASSES = 12
JOURS = 7
#: Liaisons tracées sur la carte du monde : assez pour y reconnaître les continents.
LIAISONS_TRACEES = 700


def _ville(commune, code: str) -> str:
    """« Sydney », pas « Sydney (Mascot) » ; le code quand la commune manque."""
    return code if pd.isna(commune) else str(commune).split(" (")[0]


def render_rankings() -> None:
    """Les pays d'immatriculation, puis les aéroports."""
    pays_vus = load(
        """
        select origin_country, sum(position_count) as positions
        from marts.fct_traffic_hourly
        where origin_country is not null
        group by origin_country
        order by positions desc, origin_country
        """
    )
    # Nombre d'avions vus en une heure, en moyenne : un cumul ne dirait rien.
    aeroports = load(
        """
        with recent as (
            select * from marts.fct_airport_activity
            where activity_hour > (select max(activity_hour) from marts.fct_airport_activity)
                                  - to_days(?)
        )
        select airport_iata_code, any_value(airport_municipality) as ville,
               sum(distinct_aircraft) / (select count(distinct activity_hour) from recent) as avions
        from recent
        where airport_iata_code is not null
        group by airport_iata_code
        order by avions desc, airport_iata_code
        limit ?
        """,
        (JOURS, CLASSES),
    )
    total = max(float(pays_vus["positions"].sum()), 1)
    choisi = pays.en_francais(active_filters().get("origin_country"))
    par_pays = [
        Barre(nom, n, pourcent(n / total), ton="bleu" if nom == choisi else "")
        for nom, n in zip(
            pays_vus["origin_country"].map(pays.en_francais),
            pays_vus["positions"].astype(float),
            strict=True,
        )
    ][:CLASSES]
    par_aeroport = [
        Barre(
            f"{_ville(a.ville, a.airport_iata_code)} ({a.airport_iata_code})",
            float(a.avions),
            nombre(a.avions),
        )
        for a in aeroports.itertuples()
    ]
    st.html(
        '<section class="paire alignee"><div><h2>Où les avions sont immatriculés</h2>'
        '<p class="doux">Part des positions relevées. L\'Amérique du Nord a beaucoup de '
        "récepteurs, donc beaucoup d'avions entendus.</p>"
        f"{dessins.classement(par_pays, 'Pays d’immatriculation')}</div>"
        "<div><h2>Les aéroports les plus fréquentés</h2>"
        f'<p class="doux">Avions vus en une heure à moins de 8 km, en moyenne sur {JOURS} jours.</p>'
        f"{dessins.classement(par_aeroport, 'Avions par heure et par aéroport')}</div></section>"
    )


def render_liaisons() -> None:
    """Les liaisons les plus fréquentées, les deux sens réunis."""
    try:
        bilan = load(
            """
            select count(*) as vols,
                   count(*) filter (where statut = 'complet') as complets
            from marts.fct_flights
            where first_seen >= (select max(last_seen) from marts.fct_flights) - to_days(?)
            """,
            (JOURS,),
        ).iloc[0]
    except duckdb.CatalogException:
        st.caption("Les vols reconstitués arrivent avec la prochaine mise à jour de l'entrepôt.")
        return

    liaisons = load(
        """
        with vols as (
            select least(departure_iata, arrival_iata)    as un,
                   greatest(departure_iata, arrival_iata) as deux,
                   duree_estimee_min
            from marts.fct_flights
            where statut = 'complet'
              and departure_iata <> arrival_iata
              and first_seen >= (select max(last_seen) from marts.fct_flights) - to_days(?)
        ),
        communes as (
            select iata_code, any_value(municipality) as commune
            from marts.dim_airport where iata_code is not null group by iata_code
        )
        select un, deux, any_value(a.commune) as ville_un, any_value(b.commune) as ville_deux,
               count(*) as vols, median(duree_estimee_min) as duree_min
        from vols
        left join communes as a on a.iata_code = un
        left join communes as b on b.iata_code = deux
        group by un, deux
        order by vols desc, un, deux
        limit ?
        """,
        (JOURS, CLASSES),
    )
    if liaisons.empty:
        st.caption("Aucune liaison complète sur la période.")
        return

    lignes = []
    for li in liaisons.itertuples():
        duree = vols.duree(li.duree_min)
        lignes.append(
            Barre(
                f"{_ville(li.ville_un, li.un)} – {_ville(li.ville_deux, li.deux)}",
                li.vols,
                f"{nombre(li.vols)} vols",
                note=f"{li.un}, {li.deux}" + (f", {duree} de vol" if duree else ""),
            )
        )
    part = 100 * bilan["complets"] / max(bilan["vols"], 1)
    traces = load(couches.requete_liaisons(LIAISONS_TRACEES))
    st.html(
        f"<section><h2>{dessins.texte(lignes[0].nom)}, la liaison la plus fréquentée</h2>"
        f'<p class="doux">Les {nombre(len(traces))} liaisons les plus suivies, tracées '
        f"sur le monde. Vols vus de bout en bout ces {JOURS} derniers jours, les deux sens réunis. "
        f"Un relevé par heure ne voit le décollage et l'atterrissage que de {part:.0f}\u00a0% des "
        f"{nombre(bilan['vols'])} vols : les régions bien couvertes ressortent plus.</p>"
        f"{reseau(traces)}{dessins.classement(lignes, 'Vols par liaison', large=True)}</section>"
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
