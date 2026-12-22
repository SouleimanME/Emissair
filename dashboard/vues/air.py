"""Le trafic et la qualité de l'air, avec leur incertitude."""

from __future__ import annotations

import streamlit as st

import hall
from emissair.stats import estimate
from socle.entrepot import load, par_version
from socle.texte import decimal, virgule
from vues import dessins


@par_version
def air_quality_uncertainty() -> dict | None:
    """Intervalle et p-valeur du resultat phare, par bootstrap sur grappes.

    Deux mille reechantillonnages sur un panel de quelques centaines de
    lignes : moins de trois secondes, une fois par entrepôt.
    """
    panel = load(
        """
        select airport_iata_code, distinct_aircraft, no2_ugm3
        from marts.fct_airport_hourly_air_quality
        where no2_ugm3 is not null
        """
    )
    if len(panel) < 30 or panel["airport_iata_code"].nunique() < 3:
        return None
    res = estimate(panel, "distinct_aircraft", "no2_ugm3", "airport_iata_code")
    return {
        "r": res.correlation,
        "bas": res.low,
        "haut": res.high,
        "p": res.p_value,
        "grappes": res.clusters,
        "observations": res.observations,
        "exclut_zero": res.excludes_zero,
    }


def render_air_quality() -> None:
    """Deuxième source : le trafic se lit-il dans le NO2 au sol ?"""
    liens = load(
        """
        with panel as (
            select
                distinct_aircraft,
                no2_ugm3,
                distinct_aircraft
                    - avg(distinct_aircraft) over (partition by airport_id) as ac_within,
                no2_ugm3
                    - avg(no2_ugm3) over (partition by airport_id) as no2_within
            from marts.fct_airport_hourly_air_quality
            where no2_ugm3 is not null
        )
        select
            count(*)                          as n,
            corr(distinct_aircraft, no2_ugm3) as r_naive,
            corr(ac_within, no2_within)       as r_within
        from panel
        """
    ).iloc[0]
    if not liens["n"] or liens["n"] < 100:
        return

    # Les heures de chaque aéroport, rangées des plus calmes aux plus chargées :
    # quatre barres se comparent d'un coup d'œil, six mille points non.
    quarts = load(
        """
        with rangees as (
            select distinct_aircraft, no2_ugm3,
                   ntile(4) over (partition by airport_id order by distinct_aircraft) as quart
            from marts.fct_airport_hourly_air_quality
            where no2_ugm3 is not null
        )
        select quart, avg(distinct_aircraft) as avions, avg(no2_ugm3) as no2
        from rangees group by quart order by quart
        """
    )
    part = 100 * liens["r_within"] ** 2
    fort = quarts["no2"].max()
    barres = "".join(
        f"<li><b>{nom}, {decimal(q.avions, 0)} avions</b><strong>{decimal(q.no2)} µg/m³</strong>"
        f'<i style="width:{100 * q.no2 / fort:.0f}%"></i></li>'
        for nom, q in zip(QUARTS, quarts.itertuples(), strict=False)
    )
    st.html(
        f"""
        <section class="deux"><div><h2>Le trafic aérien explique
        {"moins de 1" if part < 1 else decimal(part, 0)}\u00a0% des variations du NO<sub>2</sub></h2>
        <p class="doux">Le dioxyde d'azote mesuré au sol près des aéroports, selon le nombre
        d'avions vus dans l'heure. Les heures de chaque aéroport sont rangées des plus calmes aux
        plus chargées.</p></div><ul class="modeles">{barres}</ul></section>
        """
    )
    with st.expander("Comment ce chiffre est obtenu"):
        _statistique(float(liens["r_naive"]), float(liens["r_within"]))


def _statistique(brut: float, corrige: float) -> None:
    """La corrélation, brute puis corrigée, et sa marge d'erreur."""
    mesures = [
        (
            "Corrélation brute",
            virgule(brut, 2, "+"),
            "Entre avions et NO₂, heure par heure. 0 : aucun lien ; 1 : lien parfait",
        ),
        (
            "À l'intérieur d'un aéroport",
            virgule(corrige, 2, "+"),
            "Une fois retirée la moyenne de chacun : c'est le chiffre du titre, au carré",
        ),
    ]
    mesure = air_quality_uncertainty()
    conclusion = ""
    if mesure is not None:
        mesures += [
            (
                "Intervalle à 95\u00a0%",
                f"{virgule(mesure['bas'], 2, '+')} à {virgule(mesure['haut'], 2, '+')}",
                f"En retirant des aéroports au hasard, parmi {int(mesure['grappes'])}",
            ),
            (
                "Probabilité d'un hasard",
                virgule(mesure["p"], 3) if mesure["p"] >= 0.001 else "< 0,001",
                "Test par inversion de signe, aéroport par aéroport",
            ),
        ]
        conclusion = _conclusion(mesure)
    st.html(
        dessins.cartes(*mesures)
        + f"<p>{conclusion} Le cycle du jour et de la nuit n'est pas retiré ici. Il l'est dans "
        f'<a href="{ANALYSE}">l\'analyse complète</a>.</p>'
    )


def _conclusion(mesure: dict) -> str:
    if mesure["exclut_zero"] and mesure["p"] < 0.05:
        return "Le lien est faible, mais le hasard seul le produirait rarement."
    if not mesure["exclut_zero"] and mesure["p"] >= 0.05:
        return "Rien ne distingue ce lien du hasard."
    return "L'intervalle et le test se contredisent : on ne peut pas conclure."


ANALYSE = f"{hall.CODE_SOURCE}/blob/main/docs/analyse_trafic_qualite_air.md"

#: Les quarts d'heures d'un aéroport, du plus calme au plus chargé.
QUARTS = (
    "Heures les plus calmes",
    "Heures plutôt calmes",
    "Heures plutôt chargées",
    "Heures les plus chargées",
)
