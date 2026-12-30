"""L'indice carbone des compagnies : qui fait mieux que sa catégorie."""

from __future__ import annotations

import duckdb
import pandas as pd
import streamlit as st

from socle.cadre import choix_obligatoire
from socle.entrepot import load
from socle.texte import decimal, jour_lisible
from vues import dessins
from vues.dessins import entier, texte

#: Categories de comparaison de l'indice carbone, dans l'ordre de la page.
CATEGORIES_CARBONE = {
    "monocouloir": "Monocouloirs",
    "gros_porteur": "Gros porteurs",
    "jet_regional": "Jets régionaux",
    "turbopropulseur": "Turbopropulseurs",
}

#: Compagnies montrees de chaque cote du classement, quand il est replie.
EXTREMITES_CARBONE = 8


def extremes_carbone(indice: pd.DataFrame) -> tuple[str, pd.DataFrame] | None:
    """La categorie comparee et ses compagnies, de la plus sobre a la moins sobre.

    Monocouloirs de preference : c'est la categorie la plus fournie et la plus
    comparable d'une compagnie a l'autre. None s'il n'y a pas au moins deux
    compagnies classees.
    """
    if indice.empty:
        return None
    vols = indice.groupby("aircraft_category")["vols"].sum()
    categorie = "monocouloir" if "monocouloir" in vols.index else vols.idxmax()
    ici = indice[indice["aircraft_category"] == categorie].sort_values("indice_efficacite")
    if len(ici) < 2:
        return None
    return categorie, ici


def charger_indice_carbone() -> pd.DataFrame | None:
    """L'indice classable, ou None tant que l'entrepot ne le porte pas."""
    try:
        return load(
            """
            select airline_name, aircraft_category, vols, indice_efficacite
            from marts.fct_efficacite_compagnies
            where classable
            """
        )
    except duckdb.CatalogException:
        return None  # l'indice arrive avec la prochaine mise a jour de l'entrepot


def titre_carbone(ici: pd.DataFrame) -> str:
    """Le titre de la page : la plus sobre et la moins sobre d'une catégorie.

    Les noms viennent d'OpenFlights : échappés.
    """
    sobre, gourmande = ici.iloc[0], ici.iloc[-1]
    moins, plus = (round(abs(c["indice_efficacite"] - 100)) for c in (sobre, gourmande))
    return (
        f"{texte(sobre['airline_name'], 'La plus sobre')} émet {moins}\u00a0% de moins que la "
        f"moyenne, {texte(gourmande['airline_name'], 'la moins sobre')} {plus}\u00a0% de plus"
    )


#: Part d'avions de nouvelle génération : trois familles de flottes.
FLOTTES = (
    ("Flotte ancienne", "moins d'un avion récent sur cinq", 0.0, 0.2),
    ("Flotte mixte", "entre les deux", 0.2, 0.6),
    ("Flotte récente", "plus de trois avions récents sur cinq", 0.6, 1.01),
)


def groupes_de_flottes(ici: pd.DataFrame) -> list[tuple[str, str, float]]:
    """L'écart moyen de chaque famille, pondéré par les vols ; deux compagnies au moins."""
    groupes = []
    for nom, note, bas, haut in FLOTTES:
        part = ici["part_nouvelle_generation"].fillna(0)
        groupe = ici[(part >= bas) & (part < haut)]
        if len(groupe) < 2:
            continue
        ecart = (groupe["indice_efficacite"] * groupe["vols"]).sum() / groupe["vols"].sum() - 100
        groupes.append((nom, f"{note}, {len(groupe)} compagnies", float(ecart)))
    return groupes


def render_carbone() -> None:
    """Qui émet le moins, à catégorie d'avion et distance égales."""
    with st.container(key="champ_carbone"):
        ici = _classement()
    if ici is None:
        return

    # POURQUOI UNE COMPAGNIE FAIT MIEUX. A distance et categorie egales, ce qui
    # reste est surtout l'age des moteurs : un A320neo brule environ 14 % de
    # moins qu'un A320 sur la meme etape, d'apres la table EMEP/EEA.
    groupes = groupes_de_flottes(ici)
    flottes = (
        "<div><h2>Des avions récents, c'est moins de CO<sub>2</sub></h2>"
        '<p class="doux">Les compagnies de la catégorie, rangées par âge de leur flotte et '
        "comparées à la moyenne, à distance égale.</p>"
        f"{dessins.flottes(groupes)}</div>"
        if len(groupes) > 1
        else ""
    )
    debut, fin = ici["debut"].min(), ici["fin"].max()
    tonnes = decimal(ici["co2_tonnes"].sum() / 1e6)
    st.html(
        f"""
        <section class="paire">{flottes}<div><h2>Ce que l'indice ne dit pas</h2>
        <div class="recit"><p>Il mesure la sobriété des avions, pas un bilan complet : ni le
        remplissage, ni la densité des cabines ne sont connus.</p><p>L'estimation porte sur
        {entier(ici["vols"].sum())} vols vus de bout en bout, du {jour_lisible(debut)} au
        {jour_lisible(fin)}, soit {tonnes} millions de tonnes de CO₂. Il faut 300 vols dans la
        catégorie pour être classé.</p></div></div></section>
        """
    )
    _detail(ici)


def _classement() -> pd.DataFrame | None:
    """Le champ de la page : le titre, les réglages, les traînées."""
    try:
        indice = load(
            """
            select airline_icao, replace(airline_name, 'Sas ', 'SAS ') as airline_name,
                   aircraft_category, vols,
                   distance_moyenne_km, co2_tonnes, g_co2_siege_km,
                   indice_efficacite, part_nouvelle_generation, type_principal,
                   couverture, debut, fin
            from marts.fct_efficacite_compagnies
            where classable
            """
        )
    except duckdb.CatalogException:
        indice = pd.DataFrame()
    if indice.empty:
        st.html(
            dessins.champ(
                "Carbone",
                "Qui émet le moins de CO<sub>2</sub>, à distance égale",
                "Pas encore assez de vols complets pour classer une compagnie : il en faut 300 "
                "par catégorie d'avion.",
            )
        )
        return None

    # Le titre dit la catégorie choisie dessous : sa place d'abord, son texte ensuite.
    ouverture = st.container()
    reglage, situer = st.columns([3, 2], vertical_alignment="bottom")
    presentes = [c for c in CATEGORIES_CARBONE if c in set(indice["aircraft_category"])]
    with reglage:
        categorie = choix_obligatoire(
            "Catégorie d'avion",
            {c: CATEGORIES_CARBONE[c] for c in presentes},
            key="categorie_carbone",
        )
    ici = indice[indice["aircraft_category"] == categorie].sort_values("indice_efficacite")
    ouverture.html(
        dessins.champ(
            "Carbone",
            titre_carbone(ici),
            "CO₂ par siège et par kilomètre, à catégorie d'avion et distance égales. Vers la "
            "gauche, moins que la moyenne ; vers la droite, plus.",
        )
    )
    noms = sorted(ici["airline_name"].dropna().unique(), key=str.casefold)
    if st.session_state.get("compagnie_situee") not in noms:
        st.session_state["compagnie_situee"] = None
    with situer:
        choisie = st.selectbox(
            "Situer une compagnie",
            noms,
            index=None,
            placeholder="Son nom",
            key="compagnie_situee",
        )

    # Replié, le classement montre ses deux bouts, et la compagnie située.
    repliable = len(ici) > 2 * EXTREMITES_CARBONE
    tout = not repliable or st.session_state.get("carbone_tout", False)
    rang = pd.Series(range(len(ici)), index=ici.index)
    montrees = ici[
        tout
        | (rang < EXTREMITES_CARBONE)
        | (rang >= len(ici) - EXTREMITES_CARBONE)
        | (ici["airline_name"] == choisie)
    ]
    st.html(dessins.trainees(montrees, choisie))
    if repliable:
        st.toggle(f"Afficher les {len(ici)} compagnies", key="carbone_tout")
    return ici


def _detail(ici: pd.DataFrame) -> None:
    with st.expander("Détail par compagnie, et méthode"):
        st.dataframe(
            ici[
                [
                    "airline_name",
                    "indice_efficacite",
                    "g_co2_siege_km",
                    "vols",
                    "distance_moyenne_km",
                    "type_principal",
                    "part_nouvelle_generation",
                    "couverture",
                ]
            ].round({"indice_efficacite": 1, "g_co2_siege_km": 0, "distance_moyenne_km": 0}),
            hide_index=True,
            width="stretch",
            column_config={
                "airline_name": "Compagnie",
                "indice_efficacite": st.column_config.NumberColumn("Indice", format="localized"),
                "g_co2_siege_km": st.column_config.NumberColumn(
                    "g de CO₂ par siège-km", format="localized"
                ),
                "vols": st.column_config.NumberColumn("Vols", format="localized"),
                "distance_moyenne_km": st.column_config.NumberColumn(
                    "Distance moyenne (km)", format="localized"
                ),
                "type_principal": "Type principal",
                "part_nouvelle_generation": st.column_config.ProgressColumn(
                    "Nouvelle génération", format="percent", min_value=0, max_value=1
                ),
                "couverture": st.column_config.NumberColumn(
                    "Vols estimables",
                    format="percent",
                    help="Part des vols complets de la compagnie dont le type d'avion est estimé.",
                ),
            },
        )

        st.caption(
            "Méthode : carburant du cycle atterrissage-décollage et de la croisière "
            "interpolée à la distance orthodromique, d'après le guide EMEP/EEA 2023 "
            "(chapitre 1.A.3.a, annexe 1 ; valeurs © EUROCONTROL), 3,15 kg de CO₂ "
            "par kg de kérosène. Sièges : configuration typique de chaque type, la "
            "même pour toutes les compagnies. Seuls les vols complets (départ et "
            "arrivée observés) de compagnies de passagers sont comptés ; jets "
            "d'affaires et cargos sont exclus. Une compagnie est classée à partir "
            "de 300 vols dans la catégorie."
        )
