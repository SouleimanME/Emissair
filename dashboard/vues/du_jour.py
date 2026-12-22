"""Aujourd'hui : les aéroports qui s'écartent de leur habitude, un avion pour un avion."""

from __future__ import annotations

import duckdb
import pandas as pd
import streamlit as st

from emissair import meteo
from socle.entrepot import load, par_version
from socle.texte import jour_lisible
from vues import dessins

#: Fenêtre des écarts listés : une semaine de jours complets. Un seul jour
#: laisserait la page vide la plupart du temps.
ECARTS_JOURS = 7

#: Ceux qu'on voit d'emblée ; les autres se déplient.
ECARTS_EN_TETE = 8

#: Jours de l'historique d'un aéroport.
HISTOIRE_JOURS = 60


@par_version
def charger_ecarts() -> tuple[pd.DataFrame, pd.Timestamp] | None:
    """Un aéroport, une ligne : son écart le plus récent, les plus nets d'abord.

    Le modèle (`fct_airport_daily_deviation`) porte la statistique ; rien n'est
    décidé ici. Rend aussi le dernier jour comparé, ou None quand l'entrepôt ne
    porte pas encore la table.
    """
    try:
        dernier = load("select max(jour) as j from marts.fct_airport_daily_deviation").iloc[0]["j"]
        if dernier is None or pd.isna(dernier):
            return None
        ecarts = load(
            """
            select airport_id, airport_iata_code, airport_label, airport_municipality,
                   airport_iso_country, jour, presence_moyenne, presence_normale, score_ecart
            from marts.fct_airport_daily_deviation
            where est_inhabituel and presence_normale > 0
              and jour > (select max(jour) from marts.fct_airport_daily_deviation) - ?::integer
            order by jour desc, abs(score_ecart) desc
            """,
            (ECARTS_JOURS,),
        )
    except duckdb.CatalogException:
        return None
    try:
        # La météo du jour sur place, quand l'entrepôt porte le croisement.
        temps = load("select * from marts.fct_ecarts_meteo")
        temps = temps.drop(
            columns=[c for c in temps if c in ecarts and c not in ("airport_id", "jour")]
        )
        ecarts = ecarts.merge(temps, on=["airport_id", "jour"], how="left")
    except duckdb.CatalogException:
        pass
    jours = ecarts.groupby("airport_id")["jour"].transform("count")
    ecarts = ecarts.assign(jours=jours).drop_duplicates("airport_id")
    # De plus en plus loin de l'habitude, dans un sens ou dans l'autre.
    vus, normale = ecarts["presence_moyenne"], ecarts["presence_normale"]
    petit = pd.concat([vus, normale], axis=1).min(axis=1).clip(lower=1)
    # Un récepteur en panne fait un zéro : ces aéroports passent après les autres.
    ecarts = ecarts.assign(vide=vus <= 0, loin=(vus - normale).abs() / petit)
    return ecarts.sort_values(["vide", "loin"], ascending=[True, False]), pd.Timestamp(dernier)


@par_version
def _histoires(aeroports: tuple[int, ...]) -> dict[int, pd.DataFrame]:
    serie = load(
        """
        select airport_id, jour, presence_moyenne, presence_normale, est_inhabituel
        from marts.fct_airport_daily_deviation
        where airport_id in (select unnest(?::integer[]))
          and jour > (select max(jour) from marts.fct_airport_daily_deviation) - ?::integer
        order by jour
        """,
        (list(aeroports), HISTOIRE_JOURS),
    )
    return {int(a): groupe for a, groupe in serie.groupby("airport_id")}


def _meteo(ligne) -> str:
    """Le temps qu'il faisait, seulement quand il a pu gêner les vols."""
    connue = getattr(ligne, "meteo_connue", None)
    if pd.isna(connue) or not connue:
        return ""
    dit = meteo.explication(ligne._asdict())
    return "" if dit == meteo.CALME else dit


def render_aeroports_du_jour() -> None:
    """Les aéroports qui sortent de l'ordinaire, chacun sur sa rangée d'avions."""
    lus = charger_ecarts()
    page = "Aujourd'hui"
    if lus is None:
        with st.container(key="champ_jour"):
            st.html(
                dessins.champ(
                    page,
                    "Ce qui sort de l'ordinaire",
                    "La comparaison arrive avec la prochaine mise à jour de l'entrepôt.",
                )
            )
        return
    ecarts, dernier = lus
    n = len(ecarts)
    titre = (
        f"{n} aéroports sortent de l'ordinaire cette semaine"
        if n > 1
        else "Un aéroport sort de l'ordinaire cette semaine"
        if n
        else "Le ciel a suivi son rythme habituel cette semaine"
    )
    chapeau = (
        "Un avion dessiné vaut un avion présent autour de l'aéroport, en moyenne sur la journée. "
        "En blanc, ce qu'on y voit d'habitude. Les autres sont venus en plus ; en creux, ce "
        "qui a manqué."
        if n
        else f"Jusqu'au {jour_lisible(dernier)}, aucun aéroport ne s'est nettement écarté de sa normale."
    )
    histoires = _histoires(tuple(int(a) for a in ecarts["airport_id"])) if n else {}
    rangs = [
        dessins.escadrille(e, histoires.get(int(e.airport_id), pd.DataFrame()), _meteo(e), i == 0)
        for i, e in enumerate(ecarts.itertuples())
    ]
    tete, reste = "".join(rangs[:ECARTS_EN_TETE]), rangs[ECARTS_EN_TETE:]
    suite = (
        f'<details class="suite-aeroports"><summary>Voir {len(reste)} '
        f"autre{'s' if len(reste) > 1 else ''} aéroport{'s' if len(reste) > 1 else ''}</summary>"
        f"{''.join(reste)}</details>"
        if reste
        else ""
    )
    with st.container(key="champ_jour"):
        st.html(
            dessins.champ(page, titre, chapeau) + f'<div class="escadrilles">{tete}{suite}</div>'
        )
    if n:
        st.caption(
            f"Jusqu'au {jour_lisible(dernier)}, sept jours complets. Normale : médiane des 28 "
            "jours précédents ; écart retenu au-delà de 3,5 écarts robustes et de 30 %. Un écart "
            "peut venir du trafic réel ou des récepteurs OpenSky : une présence nulle signale le "
            "plus souvent un récepteur en panne, pas un aéroport fermé. Météo : Open-Météo sur "
            "place ; une coïncidence dans le temps, pas une preuve de cause."
        )
