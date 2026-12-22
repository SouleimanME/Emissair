"""La fiche d'un avion : photo, registre, vol en cours, altitude et vols passés."""

from __future__ import annotations

import html

import duckdb
import pandas as pd
import plotly.express as px
import streamlit as st

import pays
from emissair import routes, vols
from emissair.photos import fetch_photo, looks_military
from socle.entrepot import load
from socle.graphes import graphique, style_fig
from socle.texte import moment_lisible, nombre, phase_label, pluriel
from socle.theme import jetons
from vues import dessins
from vues.parcours import lignes_horaires

#: Une position et l'identité de son appareil : ce que la fiche et les filtres
#: lisent, qu'elle vienne de la carte ou du globe. À compléter par un `where`.
AVION_SQL = """
    select
        p.latitude, p.longitude, p.callsign, p.origin_country, p.heading_deg,
        p.barometric_altitude_ft, p.ground_speed_kt, p.flight_phase,
        p.aircraft_icao24, p.snapshot_at, p.emergency_kind,
        coalesce(a.manufacturer_group, 'Inconnu') as manufacturer_group,
        a.airline_name, a.registration, a.aircraft_type, a.manufacturer,
        a.model, a.operator, a.built_year, a.airline_country, a.airline_source
    from marts.fct_aircraft_positions p
    left join marts.dim_aircraft a using (aircraft_icao24)
"""


def premier_appareil(lignes: pd.DataFrame) -> dict | None:
    """Le premier appareil du tableau, pour sa fiche, ou None s'il est vide.

    Une colonne vide devient NaN en sortie de pandas, et NaN est "vrai" au
    sens booléen : sans cette normalisation, `airline or operator` rendrait
    le NaN et la fiche afficherait "nan" comme nom de compagnie.
    """
    if lignes.empty:
        return None
    return {
        cle: None if isinstance(val, float) and pd.isna(val) else val
        for cle, val in lignes.iloc[0].to_dict().items()
    }


#: Valeurs qui signalent une absence de donnée. La fiche détaillée ne
#: consacre pas une ligne à dire qu'elle ne sait pas : elle omet la ligne.
UNKNOWN = {"-", "Inconnu"}


@st.cache_data(ttl=86400, show_spinner=False)
def aircraft_photo(icao24: str) -> dict | None:
    """Photo de l'appareil, mise en cache 24 h.

    Une photographie ne change pas d'un jour à l'autre : un cache long évite
    de solliciter Planespotters à chaque clic, et garde la fiche instantanée
    quand on revient sur le même appareil.
    """
    photo = fetch_photo(icao24)
    return None if photo is None else photo.__dict__


def aircraft_history(icao24: str) -> pd.DataFrame:
    """Tous les relevés d'un appareil."""
    return load(
        """
        select snapshot_at, barometric_altitude_ft, ground_speed_kt, flight_phase
        from marts.fct_aircraft_positions
        where aircraft_icao24 = ?
        order by snapshot_at
        """,
        (icao24,),
    )


def render_history(icao24: str, cle: str = "carte") -> None:
    """Courbe d'altitude de l'appareil, sur toute la fenêtre d'observation."""
    if len(icao24) != 6 or any(c not in "0123456789abcdef" for c in icao24.lower()):
        return

    historique = aircraft_history(icao24.lower())
    if len(historique) < 2:
        return

    courbe = px.line(
        historique,
        x="snapshot_at",
        y="barometric_altitude_ft",
        markers=True,
        labels={"snapshot_at": "", "barometric_altitude_ft": "Altitude (ft)"},
    )
    courbe.update_traces(
        line={"width": 2.2, "color": jetons()["accent"]},
        marker={"size": 6},
        hovertemplate="%{y:,.0f} ft<br>%{x|%d/%m %H:%M} UTC<extra></extra>",
    )
    style_fig(courbe, height=260)
    st.html("<h3>Son altitude, relevé par relevé</h3>")
    courbe.update_layout(margin={"l": 8, "r": 8, "t": 6, "b": 4}, showlegend=False)
    graphique(
        courbe,
        "altitude_appareil" if cle == "carte" else f"altitude_appareil_{cle}",
    )
    st.caption(
        f"{pluriel(len(historique), 'relevé')} depuis le début de la collecte. Le trait relie des "
        "relevés espacés d'une heure au moins : ce n'est pas la trajectoire."
    )


#: Vols listes dans la fiche d'un appareil.
ROTATIONS_MAX = 6


def vols_de(icao24: str) -> pd.DataFrame:
    """Derniers vols reconstitues d'un appareil (`fct_flights`)."""
    return load(
        """
        select first_seen, callsign, departure_iata, departure_icao, depart_methode,
               arrival_iata, arrival_icao, arrivee_methode,
               duree_estimee_min, duree_observee_min, en_cours
        from marts.fct_flights
        where aircraft_icao24 = ?
          -- Un seul releve "en vol" entre deux releves au sol sur le meme
          -- terrain : le drapeau sol a clignote pendant le roulage.
          and not (statut = 'local' and observations = 1)
        order by first_seen desc
        limit ?
        """,
        (icao24, ROTATIONS_MAX),
    )


def render_rotations(icao24: str) -> None:
    """Les dernieres rotations de l'appareil : d'ou il venait, ou il est alle."""
    if len(icao24) != 6 or any(c not in "0123456789abcdef" for c in icao24.lower()):
        return
    try:
        liste = vols_de(icao24.lower())
    except duckdb.CatalogException:
        # Entrepot anterieur aux vols reconstitues : la fiche s'en passe.
        return
    if liste.empty:
        return

    st.html("<h3>Ses derniers vols</h3>" + vols.rotations_html(liste, moment_lisible))
    st.caption(
        "Reconstitués à partir des relevés. Un code en gras a été vu au sol, un code estompé est "
        "déduit, « ? » n'a pas été observé. L'heure est celle du premier relevé en vol."
    )


def _html_itineraire(avion: dict, trajet, coherent: bool) -> str | None:
    """Bandeau depart / arrivee de la fiche, avec l'avancement du vol."""
    if trajet is None:
        return None
    d, a = trajet.depart, trajet.arrivee
    e = html.escape

    def bout(aeroport, cote: str) -> str:
        lieu = aeroport.ville or aeroport.nom
        return (
            f'<div class="bout {cote}"><b>{e(aeroport.code)}</b>'
            f'<span title="{e(aeroport.nom)}">{e(lieu)}</span></div>'
        )

    if not coherent:
        return None
    part = routes.avancement(trajet, avion["latitude"], avion["longitude"])
    pct = round(100 * part)
    return (
        '<div class="itineraire">'
        + bout(d, "depart")
        + f'<div class="trajet" role="img" aria-label="{pct} % du trajet parcouru">'
        f'<span style="width:{pct}%"></span><i style="left:{pct}%"></i></div>'
        + bout(a, "arrivee")
        + "</div>"
    )


def _absente(brute) -> bool:
    return brute is None or (isinstance(brute, float) and pd.isna(brute))


def _valeur(aircraft: dict, cle: str, sinon: str = "-") -> str:
    brute = aircraft.get(cle)
    return sinon if _absente(brute) or brute == "" else str(brute)


def _mesure(aircraft: dict, cle: str, unite: str) -> str:
    """Une mesure et son unité ; une valeur absente s'affiche comme absente.

    Écrire "0 ft" pour une altitude non transmise inventerait une donnée.
    """
    brute = aircraft.get(cle)
    if _absente(brute):
        return "-"
    # Le degré se colle au nombre ; les autres unités s'en séparent.
    espace = "" if unite.startswith("°") else "\u00a0"
    return f"{nombre(float(brute))}{espace}{unite}"


def _annee(aircraft: dict) -> str:
    """L'année de construction, entière.

    La jointure avec les positions rend la colonne flottante dès qu'un
    appareil n'a pas d'année connue : sans conversion, 2011 s'afficherait
    "2011.0", et un séparateur de milliers en ferait "2 011".
    """
    brute = aircraft.get("built_year")
    return "-" if _absente(brute) else str(int(brute))


def _render_photo(icao24: str) -> None:
    photo = aircraft_photo(icao24) if icao24 else None
    if not photo:
        st.caption("Planespotters n'a pas de photo de cet appareil.")
        return
    st.image(photo["thumbnail_url"], width="stretch")
    # L'auteur vient d'un site ouvert à tous : échappé, jamais lu comme du Markdown.
    auteur = dessins.texte(photo.get("photographer"), "auteur inconnu")
    lien = photo.get("page_url")
    source = (
        f'<a href="{html.escape(lien)}" rel="noopener">Planespotters</a>'
        if lien
        else "Planespotters"
    )
    st.html(f'<p class="credit">Photo : {auteur}, {source}</p>')


def _render_titre(aircraft: dict, militaire: bool) -> None:
    """L'indicatif et l'exploitant.

    Ils viennent de sources externes et entrent dans du HTML brut : ils sont
    échappés, faute de quoi une valeur mal formée - ou malveillante -
    s'exécuterait dans la page.
    """
    exploitant = _valeur(aircraft, "airline_name", "") or _valeur(
        aircraft, "operator", "Exploitant inconnu"
    )
    title = html.escape(_valeur(aircraft, "callsign", "(sans indicatif)"))
    subtitle = html.escape(exploitant)
    pastille = "<small>Sans doute un appareil d'État</small>" if militaire else ""
    st.html(f'<h3 class="fiche-titre">{title}{pastille}<span>{subtitle}</span></h3>')


def _render_itineraire(aircraft: dict, trajet, coherent: bool, depart, contredit: bool) -> None:
    """L'itinéraire publié s'il tient, sinon pourquoi il n'est pas affiché."""
    bandeau = _html_itineraire(aircraft, trajet, coherent)
    if bandeau:
        st.markdown(bandeau, unsafe_allow_html=True)
        st.caption(
            f"Itinéraire publié pour l'indicatif {html.escape(trajet.indicatif)} "
            "([adsbdb](https://www.adsbdb.com)), vérifié : il passe par la position "
            "observée. Le signal ADS-B ne transporte ni départ ni destination."
        )
    elif trajet is not None and contredit:
        st.caption(
            f"L'itinéraire publié pour cet indicatif part de {html.escape(trajet.depart.code)}, "
            "mais adsb.lol a vu l'avion décoller ailleurs : indicatif réaffecté ou base "
            "en retard. Il n'est pas affiché."
        )
    elif trajet is not None:
        st.caption(
            f"L'itinéraire publié pour cet indicatif ({html.escape(trajet.depart.code)} "
            f"vers {html.escape(trajet.arrivee.code)}) ne passe pas par la position "
            "observée : indicatif réaffecté ou base en retard. Il n'est pas affiché."
        )
    elif depart and depart["vu"]:
        st.caption(
            "Destination inconnue : le signal ADS-B ne la transporte pas, et aucun "
            "itinéraire n'est publié pour cet indicatif (vol privé, militaire, ou "
            "indicatif non référencé)."
        )
    else:
        st.caption(
            "Départ et destination inconnus : le signal ADS-B ne les transporte pas, "
            "et aucun itinéraire n'est publié pour cet indicatif (vol privé, "
            "militaire, ou indicatif non référencé)."
        )


def _render_horaires(aircraft: dict, trajet, coherent: bool, depart: dict | None) -> None:
    """Décollage et arrivée, avec la source et la précision de chacun."""
    horaires = lignes_horaires(aircraft, trajet, coherent, depart)
    if not horaires:
        return
    st.html(dessins.fiche(horaires))
    sources = []
    if depart:
        sources.append(
            (
                "décollage lu dans la trace du jour d'[adsb.lol](https://adsb.lol), "
                "à la minute près"
                if depart["vu"]
                else "première position de ce vol dans la trace du jour "
                "d'[adsb.lol](https://adsb.lol) : l'avion a décollé hors de portée "
                "de ses récepteurs"
            )
            + " (licence ODbL)"
        )
    if "Arrivée estimée" in horaires:
        sources.append("arrivée estimée si l'avion garde sa vitesse actuelle")
    phrase = " ; ".join(sources)
    st.caption(phrase[0].upper() + phrase[1:] + ".")


def _render_caracteristiques(aircraft: dict, militaire: bool) -> None:
    details = {
        "Altitude": _mesure(aircraft, "barometric_altitude_ft", "ft"),
        "Vitesse": _mesure(aircraft, "ground_speed_kt", "kt"),
        "Cap": _mesure(aircraft, "heading_deg", "°"),
        "Phase de vol": phase_label(_valeur(aircraft, "flight_phase")),
        "Immatriculation": _valeur(aircraft, "registration"),
        "Type": _valeur(aircraft, "aircraft_type"),
        # Le constructeur exact manque pour quatre appareils sur dix, pas son groupe.
        "Constructeur": _valeur(aircraft, "manufacturer", "")
        or _valeur(aircraft, "manufacturer_group"),
        "Modèle": _valeur(aircraft, "model"),
        "Année": _annee(aircraft),
        "Exploitant": _valeur(aircraft, "operator"),
        "Pays": pays.en_francais(_valeur(aircraft, "origin_country")),
        "Adresse OACI": _valeur(aircraft, "aircraft_icao24"),
    }
    st.html(dessins.fiche({k: v for k, v in details.items() if v not in UNKNOWN}))
    if militaire:
        st.caption("« Appareil d'État » est déduit du nom de l'exploitant, et peut être faux.")


def render_aircraft_card(
    aircraft: dict | None,
    trajet=None,
    coherent: bool = False,
    *,
    depart: dict | None = None,
    contredit: bool = False,
    cle: str = "carte",
) -> None:
    """Fiche detaillee de l'appareil choisi (clic sur la carte, recherche, ou globe).

    `cle` distingue la fiche du globe de celle de la carte : les deux peuvent
    etre ouvertes ensemble, et leurs widgets ne doivent pas se confondre.
    Seule la fiche de la carte a son bouton « Fermer » : celle du globe se
    ferme en arretant le suivi, sur le globe.

    Rien ne s'affiche tant qu'aucun appareil n'est choisi : la fiche est un
    approfondissement, pas un element permanent qui occuperait la page.
    `aircraft` est la ligne du DERNIER releve (voir `avion_choisi`) : altitude
    et vitesse suivent le rafraichissement au lieu de rester figees au clic.
    """
    if not aircraft:
        return

    icao24 = _valeur(aircraft, "aircraft_icao24", "")
    militaire = looks_military(aircraft.get("operator"), aircraft.get("airline_name"))

    st.divider()
    colonne_photo, colonne_texte = st.columns([1, 2])
    with colonne_photo:
        _render_photo(icao24)
    with colonne_texte:
        _render_titre(aircraft, militaire)
        _render_itineraire(aircraft, trajet, coherent, depart, contredit)
        _render_horaires(aircraft, trajet, coherent, depart)
        _render_caracteristiques(aircraft, militaire)

    if icao24:
        render_rotations(icao24)
        render_history(icao24, cle)
    if cle == "carte" and st.button("Fermer la fiche", type="tertiary", key="fiche_fermer"):
        st.session_state["avion_choisi"] = None
        st.rerun(scope="fragment")
