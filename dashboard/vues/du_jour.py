"""Aujourd'hui : les aéroports qui s'écartent de leur habitude, un avion pour un avion."""

from __future__ import annotations

import duckdb
import pandas as pd
import streamlit as st

from emissair import ecarts as controle
from socle.entrepot import load, par_version
from socle.texte import decimal, jour_lisible
from vues import dessins

#: Fenêtre des écarts listés : une semaine de jours complets. Un seul jour
#: laisserait la page vide la plupart du temps.
ECARTS_JOURS = 7

#: Ceux qu'on voit d'emblée ; les autres se déplient.
ECARTS_EN_TETE = 8

#: Jours de l'historique d'un aéroport.
HISTOIRE_JOURS = 60


@par_version
def _tous_les_ecarts() -> tuple[pd.DataFrame, pd.Timestamp] | None:
    """Les écarts de la semaine, avec leur météo et leur verdict : un par aéroport et par jour.

    Les modèles décident (`fct_airport_daily_deviation` pour la statistique,
    `fct_ecarts_verifies` pour le verdict) ; rien n'est décidé ici. Rend aussi
    le dernier jour comparé, ou None quand l'entrepôt ne porte pas la table.
    """
    try:
        dernier = load("select max(jour) as j from marts.fct_airport_daily_deviation").iloc[0]["j"]
        if dernier is None or pd.isna(dernier):
            return None
        ecarts = load(
            """
            select airport_id, airport_iata_code, e.airport_label, airport_municipality,
                   airport_iso_country, jour, presence_moyenne, presence_normale, score_ecart,
                   airport_type, ville_partagee
            from marts.fct_airport_daily_deviation as e
            left join (
                -- Londres, Bangkok, New York : la ville seule ne dit pas lequel.
                select airport_id, airport_type,
                       count(*) filter (where airport_type = 'large_airport') over (
                           partition by iso_country,
                                        split_part(split_part(municipality, ' (', 1), ',', 1)
                       ) > 1 as ville_partagee
                from marts.dim_airport
            ) using (airport_id)
            where est_inhabituel and presence_normale > 0
              and jour > (select max(jour) from marts.fct_airport_daily_deviation) - ?::integer
            order by jour desc, abs(score_ecart) desc
            """,
            (ECARTS_JOURS,),
        )
    except duckdb.CatalogException:
        return None
    # La météo du jour sur place, puis le verdict : l'entrepôt publié avant eux ne les porte pas.
    for requete in (
        "select * from marts.fct_ecarts_meteo",
        "select airport_id, jour, verdict, ecart_vols, fermeture from marts.fct_ecarts_verifies",
    ):
        try:
            ajout = load(requete)
        except duckdb.CatalogException:
            continue
        ajout = ajout.drop(
            columns=[c for c in ajout if c in ecarts and c not in ("airport_id", "jour")]
        )
        ecarts = ecarts.merge(ajout, on=["airport_id", "jour"], how="left")
    if "verdict" not in ecarts:
        ecarts["verdict"] = None
    return ecarts, pd.Timestamp(dernier)


def _par_aeroport(ecarts: pd.DataFrame) -> pd.DataFrame:
    """Un aéroport, une ligne : son écart le plus récent. Vérifiés d'abord, puis les plus nets."""
    jours = ecarts.groupby("airport_id")["jour"].transform("count")
    ecarts = ecarts.assign(jours=jours).drop_duplicates("airport_id")
    # De plus en plus loin de l'habitude, dans un sens ou dans l'autre.
    vus, normale = ecarts["presence_moyenne"], ecarts["presence_normale"]
    petit = pd.concat([vus, normale], axis=1).min(axis=1).clip(lower=1)
    # Un récepteur en panne fait un zéro : ces aéroports passent après les autres.
    ecarts = ecarts.assign(
        doute=ecarts["verdict"].ne(controle.CONFIRME),
        vide=vus <= 0,
        loin=(vus - normale).abs() / petit,
    )
    return ecarts.sort_values(["doute", "vide", "loin"], ascending=[True, True, False])


def charger_ecarts() -> tuple[pd.DataFrame, pd.Timestamp] | None:
    """Les aéroports sortis de l'ordinaire, sans ceux dont seule l'antenne a changé."""
    lus = _tous_les_ecarts()
    if lus is None:
        return None
    ecarts, dernier = lus
    return _par_aeroport(ecarts[ecarts["verdict"].ne(controle.ANTENNE)]), dernier


def _ecartes() -> pd.DataFrame:
    """Les aéroports écartés : leurs vols étaient normaux, seule l'antenne a changé."""
    lus = _tous_les_ecarts()
    if lus is None:
        return pd.DataFrame()
    ecarts = lus[0]
    antenne = ecarts["verdict"].eq(controle.ANTENNE)
    montres = ecarts.loc[~antenne, "airport_id"]
    return _par_aeroport(ecarts[antenne & ~ecarts["airport_id"].isin(montres)])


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


def _antennes(ecartes: pd.DataFrame) -> str:
    """Les fausses alertes, repliées : dire ce qu'on n'affiche pas, et pourquoi."""
    n = len(ecartes)
    if not n:
        return ""
    s = "s" if n > 1 else ""
    lignes = [
        (
            dessins.ville(e, "Un aéroport"),
            f"{decimal(e.presence_moyenne)} au lieu de {decimal(e.presence_normale)}",
            f"{100 * (1 + e.ecart_vols):.0f}\u00a0% de leur normale",
        )
        for e in ecartes.itertuples()
    ]
    return (
        f'<details class="ecartes"><summary>{n} fausse{s} alerte{s} écartée{s} : '
        "l'antenne a changé, pas le trafic</summary>"
        "<p>Le contrôle suit les vols de chaque aéroport à plus de 500\u00a0km de lui, "
        "là où son antenne ne porte pas. S'ils volent comme d'habitude, rien ne s'est passé\u00a0: "
        "un récepteur voisin s'est allumé ou s'est tu.</p>"
        f"{dessins.tableau(('Aéroport', 'Avions vus', 'Ses vols, ailleurs'), lignes)}</details>"
    )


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
        dessins.escadrille(
            e,
            histoires.get(int(e.airport_id), pd.DataFrame()),
            controle.constat(e._asdict()),
            i == 0,
        )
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
            dessins.champ(page, titre, chapeau)
            + f'<div class="escadrilles">{tete}{suite}{_antennes(_ecartes())}</div>'
        )
    if n:
        st.caption(
            f"Sept jours complets, jusqu'au {jour_lisible(dernier).rstrip('.')}. L'habitude est la "
            "médiane des 28 jours d'avant. Un aéroport sans aucun avion a le plus souvent perdu son récepteur : "
            "il n'est pas fermé pour autant."
        )
