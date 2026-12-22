"""Le relevé affiché comparé à ses habitudes : volume, aéroports, déroutements."""

from __future__ import annotations

import html

import duckdb
import pandas as pd
import streamlit as st

from emissair import habitudes
from socle.entrepot import load
from socle.texte import nombre, pluriel, pourcentage
from vues.dessins import Barre, classement
from vues.parcours import aeroports_commerciaux, itineraire

JOURS_SEMAINE = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]

#: Au-delà, les candidats au déroutement ne sont pas tous recoupés avec leur
#: itinéraire publié : un appel par candidat, à une source gratuite.
DEROUTEMENTS_RECOUPES_MAX = 12


def _barre_plage(comparaison) -> str:
    """La plage habituelle en gris, la médiane d'un trait, la mesure d'un losange."""
    bas = min(comparaison.bas, comparaison.mesure) * 0.92
    haut = max(comparaison.haut, comparaison.mesure) * 1.04
    etendue = max(haut - bas, 1.0)

    def x(v: float) -> float:
        return round(100 * (v - bas) / etendue, 2)

    return (
        '<div class="jauge" role="img" aria-label="Mesure comparée à la plage habituelle">'
        f'<span class="plage" style="left:{x(comparaison.bas)}%;'
        f'width:{x(comparaison.haut) - x(comparaison.bas)}%"></span>'
        f'<span class="normale" style="left:{x(comparaison.normale)}%"></span>'
        f'<span class="mesure" style="left:{x(comparaison.mesure)}%"></span>'
        f'<small style="left:{x(comparaison.bas)}%">{nombre(comparaison.bas)}</small>'
        f'<small style="left:{x(comparaison.haut)}%">{nombre(comparaison.haut)}</small>'
        "</div>"
    )


def render_habitudes(positions: pd.DataFrame, en_direct: bool) -> None:
    """Le relevé affiché, comparé au même jour de semaine et à la même heure."""
    if positions is None or positions.empty:
        return
    instant = pd.Timestamp(positions["snapshot_at"].iloc[0])
    instant = instant.tz_localize("UTC") if instant.tzinfo is None else instant.tz_convert("UTC")
    jour, heure = instant.isoweekday(), instant.hour
    try:
        normales = load(
            "select * from marts.fct_normale_horaire where jour_semaine = ? and heure_utc = ?",
            (jour, heure),
        )
    except duckdb.CatalogException:
        return

    quand = "maintenant" if en_direct else "au dernier relevé"
    st.html(f"<section>{_volume(positions, normales, quand, jour, heure)}</section>")
    gauche, droite = st.columns(2, gap="large")
    with gauche:
        _aeroports(positions, normales, quand)
    with droite:
        st.html("<h3>Déroutements probables</h3>")
        render_deroutements(positions)


TITRES = {
    "au-dessus": "Plus d'avions que d'habitude",
    "en dessous": "Moins d'avions que d'habitude",
    "dans la plage": "Autant d'avions que d'habitude",
}


def _volume(positions, normales, quand: str, jour: int, heure: int) -> str:
    comparaison = habitudes.comparer_monde(positions, normales)
    if comparaison is None or comparaison.ecart is None:
        return "<h2>Par rapport à d'habitude</h2>"
    return (
        f"<h2>{TITRES[comparaison.verdict]}</h2>"
        f'<p class="habitude-phrase"><b>{nombre(comparaison.mesure)}</b> avions en vol {quand}, '
        f"contre <b>{nombre(comparaison.normale)}</b> d'habitude un {JOURS_SEMAINE[jour - 1]} à "
        f"{heure} h UTC ({pourcentage(comparaison.ecart)}).</p>{_barre_plage(comparaison)}"
        f'<p class="doux">En gris, la plage de huit relevés sur dix depuis huit semaines. Le trait '
        "marque l'habitude, le losange la mesure.</p>"
    )


def _aeroports(positions, normales, quand: str) -> None:
    inhabituels = habitudes.aeroports_inhabituels(positions, normales).head(6)
    barres = []
    for _, a in inhabituels.iterrows():
        code = a["airport_iata_code"]
        code = a["airport_icao_code"] if pd.isna(code) or not code else code
        lieu = a["airport_municipality"]
        lieu = a["airport_label"] if pd.isna(lieu) or not lieu else lieu
        barres.append(
            Barre(
                f"{str(lieu).split(' (')[0]} ({code})",
                abs(float(a["ecart"])),
                pourcentage(a["ecart"]),
                note=f"{pluriel(round(a['mesure']), 'avion')}, {nombre(a['normale'])} d'habitude",
                ton="" if a["ecart"] > 0 else "bleu",
            )
        )
    st.html(
        "<h3>Aéroports hors de leurs habitudes</h3>"
        + (
            '<p class="doux">Au sol ou en approche, à moins de 8 km. En rose, plus d\'avions ; en '
            "bleu, moins.</p>" + classement(barres, "Écart à l'habitude, par aéroport")
            if barres
            else f'<p class="doux">Aucun aéroport ne sort de sa plage {quand}.</p>'
        )
    )


def render_deroutements(positions: pd.DataFrame) -> None:
    aeroports = aeroports_commerciaux()
    candidats = habitudes.candidats_deroutement(positions, aeroports)
    indicatifs = candidats["callsign"].str.strip().dropna().unique().tolist()
    destinations = (
        load(
            """
            select * from marts.fct_destinations_habituelles
            where callsign in (select unnest(?::varchar[]))
            """,
            (indicatifs,),
        )
        if indicatifs
        else pd.DataFrame()
    )
    ecarts = habitudes.deroutements_probables(candidats, destinations)
    par_id = aeroports.set_index("airport_id")

    confirmes = []
    for _, d in ecarts.head(DEROUTEMENTS_RECOUPES_MAX).iterrows():
        approche = par_id.loc[d["airport_id"]]
        trajet = itineraire(d["callsign"])
        if habitudes.confirme(d, trajet, approche):
            confirmes.append((d, approche, trajet))

    if not confirmes:
        st.html(
            f'<p class="doux">Aucun sur {pluriel(len(candidats), "vol")} en approche. Il en faut '
            "deux preuves : l'indicatif n'atterrit pas là d'habitude, et son itinéraire publié dit "
            "autre chose.</p>"
        )
        return
    for d, approche, trajet in confirmes:
        code = html.escape(str(approche["iata_code"] or approche["icao_code"]))
        ville = html.escape(str(approche["municipality"] or approche["airport_label"]))
        st.html(
            f"<p class='deroute'><b>{html.escape(d['callsign'])}</b> en approche de "
            f"<b>{code}</b> ({ville}), au lieu de {html.escape(trajet.arrivee.code)} "
            f"({html.escape(trajet.arrivee.ville or trajet.arrivee.nom)}), à "
            f"{nombre(d['eloignement_km'])}\u00a0km. Vu {d['jours']} jours sur "
            f"{d['jours_indicatif']} en approche de sa destination habituelle.</p>"
        )
        st.button(
            "Voir sur la carte",
            key=f"deroute_{d['aircraft_icao24']}",
            type="tertiary",
            on_click=lambda icao=d["aircraft_icao24"]: st.session_state.update(avion_choisi=icao),
        )
    st.caption("Une approche n'est pas un atterrissage : l'avion peut remettre les gaz.")
