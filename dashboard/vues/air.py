"""Le trafic et la qualité de l'air, avec leur incertitude."""

from __future__ import annotations

import streamlit as st

from emissair.stats import estimate
from socle.entrepot import load, par_version
from socle.texte import decimal, virgule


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


def render_uncertainty() -> None:
    """Ce que vaut le resultat phare, au-dela du nombre.

    Un coefficient publie nu ne dit pas s'il est distinguable du hasard.
    Deux precautions sont imposees par la structure du panel : les heures
    d'un meme aeroport ne sont pas independantes, et il n'y a qu'une
    quinzaine d'aeroports. L'intervalle et le test raisonnent donc tous deux
    par AEROPORT : l'un les reechantillonne, l'autre inverse le signe de
    leur contribution.
    """
    mesure = air_quality_uncertainty()
    if mesure is None:
        return

    st.markdown("**Ce que vaut ce chiffre**")

    gauche, milieu, droite = st.columns(3)
    gauche.metric(
        "IC à 95 %",
        f"[{virgule(mesure['bas'], 2, '+')} ; {virgule(mesure['haut'], 2, '+')}]",
        help=(
            "Bootstrap par grappes : on retire des AÉROPORTS avec remise, pas "
            "des heures. Les heures d'un même aéroport se ressemblent trop "
            "pour compter comme des témoignages indépendants."
        ),
    )
    milieu.metric(
        "p (par aéroport)",
        virgule(mesure["p"], 3) if mesure["p"] >= 0.001 else "< 0,001",
        help=(
            "Chaque aéroport apporte sa part du lien. Sans lien réel, cette "
            "part serait aussi souvent positive que négative : on inverse son "
            "signe pour toutes les combinaisons d'aéroports, et on compte "
            "celles qui font au moins aussi fort que la donnée réelle. Les "
            "heures d'un même aéroport ne comptent pas comme des témoins "
            "indépendants : le NO2 d'une heure ressemble trop à celui de la "
            "suivante."
        ),
    )
    droite.metric("Grappes", int(mesure["grappes"]))

    significatif = mesure["p"] < 0.05
    if mesure["exclut_zero"] and significatif:
        verdict = (
            "L'intervalle **exclut zéro** et le hasard reproduit rarement un "
            "lien aussi marqué : l'inversion de signe n'est pas un accident "
            "d'échantillonnage."
        )
    elif not mesure["exclut_zero"] and not significatif:
        verdict = (
            "L'intervalle **contient zéro** et le test le confirme : à ce stade "
            "de la collecte, on ne peut pas distinguer ce lien du hasard."
        )
    else:
        verdict = (
            "**Résultat à la limite** : l'intervalle et le test ne tranchent pas "
            "dans le même sens. On ne conclut pas."
        )
    st.caption(
        f"{verdict} Sur {int(mesure['observations'])} heures-aéroport réparties "
        f"en {int(mesure['grappes'])} aéroports. **La limite à garder en tête** : "
        f"{int(mesure['grappes'])} grappes, c'est peu, et un intervalle calculé "
        "sur si peu de groupes est lui-même incertain."
    )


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
        st.info(
            "Pas encore assez de données croisées trafic / qualité de l'air. "
            "La deuxième source (Open-Météo) se remplit avec le pipeline.",
        )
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
        {"moins de 1" if part < 1 else decimal(part, 0)}\u00a0% des variations du NO₂</h2>
        <p class="doux">Le dioxyde d'azote mesuré au sol près des aéroports, selon le nombre
        d'avions vus dans l'heure. Les heures de chaque aéroport sont rangées des plus calmes aux
        plus chargées.</p></div><ul class="modeles">{barres}</ul></section>
        """
    )
    with st.expander("La statistique, et ce qu'elle vaut"):
        gauche, droite = st.columns(2)
        gauche.metric(
            "r brut",
            virgule(liens["r_naive"], 2, "+"),
            help=(
                "Coefficient de corrélation de Pearson entre le nombre "
                "d'avions et le NO2, par heure. Sans unité, de -1 à +1 "
                "(0 = aucun lien). Le NO2 est mesuré en µg/m³."
            ),
        )
        droite.metric(
            "r intra-aéroport",
            virgule(liens["r_within"], 2, "+"),
            help=(
                "Même coefficient, après retrait de la moyenne de chaque "
                "aéroport. La corrélation brute, positive, tombe à presque "
                "rien : elle venait surtout des différences entre aéroports."
            ),
        )
        st.caption(
            "r : coefficient de corrélation de Pearson (sans unité, -1 à +1). Le cycle jour/nuit "
            "et l'effet du jour ne sont pas retirés ici ; ils le sont dans l'analyse complète, "
            "`docs/analyse_trafic_qualite_air.md`."
        )
        render_uncertainty()


#: Les quarts d'heures d'un aéroport, du plus calme au plus chargé.
QUARTS = (
    "Heures les plus calmes",
    "Heures plutôt calmes",
    "Heures plutôt chargées",
    "Heures les plus chargées",
)
