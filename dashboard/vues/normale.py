"""Le relevé affiché comparé à ses habitudes : volume, aéroports, déroutements."""

from __future__ import annotations

import html

import duckdb
import pandas as pd
import streamlit as st

from emissair import habitudes
from socle.entrepot import load
from socle.texte import nombre, pourcentage
from vues.dessins import texte
from vues.parcours import aeroports_commerciaux, itineraire

JOURS_SEMAINE = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]

#: Au-delà, les candidats au déroutement ne sont pas tous recoupés avec leur
#: itinéraire publié : un appel par candidat, à une source gratuite.
DEROUTEMENTS_RECOUPES_MAX = 12


def _barre_plage(comparaison) -> str:
    """Jauge horizontale : la plage habituelle, la normale, et la mesure."""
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
        "</div>"
    )


def render_habitudes(positions: pd.DataFrame, en_direct: bool) -> None:
    """Le relevé affiché comparé à ses habitudes : volume, aéroports, déroutements.

    Le nombre d'avions en vol ne dit rien seul : il faut le comparer au même
    jour de semaine, à la même heure (`fct_normale_horaire`). Et un vol de
    ligne en approche d'un aéroport qui n'est pas sa destination habituelle
    (`fct_destinations_habituelles`), confirmé par son itinéraire publié,
    est probablement dérouté.
    """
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
        st.caption(
            "La comparaison aux habitudes apparaîtra après la prochaine construction de l'entrepôt."
        )
        return

    st.divider()
    st.subheader("Comparé à d'habitude")
    quand = "maintenant" if en_direct else "au dernier relevé"
    moment = f"un {JOURS_SEMAINE[jour - 1]} à {heure} h UTC"

    comparaison = habitudes.comparer_monde(positions, normales)
    if comparaison is not None and comparaison.ecart is not None:
        verdict = {
            "au-dessus": "au-dessus de la plage habituelle",
            "en dessous": "en dessous de la plage habituelle",
            "dans la plage": "dans la plage habituelle",
        }[comparaison.verdict]
        st.markdown(
            f'<p class="habitude-phrase"><b>{nombre(comparaison.mesure)}</b> avions en vol '
            f"{quand}. {moment[0].upper() + moment[1:]}, il y en a d'habitude "
            f"<b>{nombre(comparaison.normale)}</b> ({pourcentage(comparaison.ecart)}) : "
            f"{verdict}, qui va de {nombre(comparaison.bas)} à {nombre(comparaison.haut)}."
            "</p>" + _barre_plage(comparaison),
            unsafe_allow_html=True,
        )
        st.caption(
            f"Normale : médiane des {comparaison.releves} relevés de {moment} sur les huit "
            "dernières semaines ; plage : du 10e au 90e centile. Une heure de semaine "
            "comparée à elle-même, car le trafic suit le jour et la nuit des continents."
        )

    gauche, droite = st.columns(2, gap="large")
    with gauche:
        st.markdown("**Aéroports hors de leurs habitudes**")
        inhabituels = habitudes.aeroports_inhabituels(positions, normales).head(6)
        if inhabituels.empty:
            st.caption(f"Aucun aéroport actif ne sort nettement de sa plage {quand}.")
        else:
            lignes = []
            for _, a in inhabituels.iterrows():
                code = texte(a["airport_iata_code"]) or texte(a["airport_icao_code"])
                ville = texte(a["airport_municipality"]) or texte(a["airport_label"])
                sens = "plus" if a["ecart"] > 0 else "moins"
                lignes.append(
                    f'<li><b>{code}</b> <span class="lieu">{ville}</span> : '
                    f"{nombre(a['mesure'])} appareil{'s' if a['mesure'] > 1 else ''}, "
                    f"d'habitude {nombre(a['normale'])} "
                    f'<span class="{sens}">({pourcentage(a["ecart"])})</span></li>'
                )
            st.markdown(
                f'<ul class="habitude-liste">{"".join(lignes)}</ul>', unsafe_allow_html=True
            )
            st.caption(
                "Appareils au sol ou en approche dans un rayon de 8 km. Une heure isolée est "
                "bruitée : ne sont listés que les écarts de 40 % au moins, hors de la plage "
                "habituelle, sur une normale d'au moins cinq appareils."
            )

    with droite:
        st.markdown("**Déroutements probables**")
        render_deroutements(positions, quand)


def render_deroutements(positions: pd.DataFrame, quand: str) -> None:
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
        st.caption(
            f"Aucun {quand}. {len(candidats)} vols en approche finale ont été comparés à "
            f"leurs destinations habituelles ; {len(ecarts)} écart(s), aucun confirmé par "
            "l'itinéraire publié. Un déroutement est rare : quelques-uns par jour dans le monde."
        )
    for d, approche, trajet in confirmes:
        code = html.escape(str(approche["iata_code"] or approche["icao_code"]))
        ville = html.escape(str(approche["municipality"] or approche["airport_label"]))
        st.markdown(
            f"<p class='deroute'><b>{html.escape(d['callsign'])}</b> en approche de "
            f"<b>{code}</b> ({ville}), au lieu de {html.escape(trajet.arrivee.code)} "
            f"({html.escape(trajet.arrivee.ville or trajet.arrivee.nom)}), à "
            f"{nombre(d['eloignement_km'])} km. Vu {d['jours']} jours sur "
            f"{d['jours_indicatif']} en approche de sa destination habituelle.</p>",
            unsafe_allow_html=True,
        )
        st.button(
            "Voir sur la carte",
            key=f"deroute_{d['aircraft_icao24']}",
            type="tertiary",
            on_click=lambda icao=d["aircraft_icao24"]: st.session_state.update(avion_choisi=icao),
        )
    st.caption(
        "Deux sources doivent s'accorder : l'historique (où cet indicatif atterrit "
        "d'habitude) et l'itinéraire publié. L'aéroport approché doit aussi se trouver sur "
        "le chemin. Une approche n'est pas un atterrissage : l'avion peut remettre les gaz."
    )
