"""Le panneau des arrivées : les derniers avions vus se poser, comme en aérogare.

Chaque ligne est un vol reconstitué (`fct_flights`) : l'avion a été vu près de
l'aéroport, et son départ est connu. Rien d'autre n'y figure, ni horaire
officiel ni retard : le site n'en a pas la source.

Les lettres sont écrites par le serveur, une par volet. `client/panneau.js` ne
fait que les basculer, quand le visiteur choisit un autre aéroport.

SÉCURITÉ. Requêtes fixes, valeurs en paramètres liés ; chaque lettre venue des
données passe par `html.escape`.
"""

from __future__ import annotations

import html
from collections.abc import Sequence

import duckdb
import pandas as pd
import streamlit as st

import client
from socle.entrepot import load, par_version
from vues import dessins

#: Lignes du panneau, et la fenêtre où elles sont prises : au-delà d'un jour,
#: une heure sans sa date ne dirait plus rien.
LIGNES, FENETRE_H = 8, 24

#: Les colonnes, et leur nombre de volets.
COLONNES = (("Heure", 5), ("Vol", 8), ("Provenance", 18), ("Compagnie", 20))

#: L'aéroport montré d'abord, s'il a de quoi remplir le panneau.
D_ABORD = "CDG"

#: Les arrivées de la fenêtre : une compagnie, d'un aéroport de ligne à un autre.
#: Un aéroport moyen ne compte que si l'avion y a été vu au sol : déduit d'une
#: escale, c'est souvent le terrain voisin du vrai (Hawthorne pour Los Angeles).
#: `?` est la fenêtre, en heures.
ARRIVEES_SQL = """
select f.arrival_airport_id, f.last_seen, f.callsign, c.airline_name, d.airport_type,
       d.airport_label, d.iata_code as airport_iata_code, d.municipality as airport_municipality
from marts.fct_flights as f
join marts.dim_airport as d on d.airport_id = f.departure_airport_id
join marts.dim_airline as c on c.airline_icao = left(f.callsign, 3)
where f.departure_airport_id <> f.arrival_airport_id
  and d.has_scheduled_service
  and (d.airport_type = 'large_airport'
       or (d.airport_type = 'medium_airport' and f.depart_methode = 'sol'))
  and f.last_seen > (select max(last_seen) from marts.fct_flights) - to_hours(?)
order by f.last_seen desc, f.callsign
"""

#: Les grands aéroports, par ordre alphabétique, avec de quoi les distinguer.
AEROPORTS_SQL = """
select airport_id, airport_type, airport_label, iata_code as airport_iata_code,
       municipality as airport_municipality,
       count(*) over (
           partition by iso_country, split_part(split_part(municipality, ' (', 1), ',', 1)
       ) > 1 as ville_partagee
from marts.dim_airport
where airport_type = 'large_airport' and iata_code is not null
order by municipality, iata_code
"""


@par_version
def _toutes_les_arrivees() -> pd.DataFrame:
    """Les arrivées de la fenêtre, partout, la plus récente en tête."""
    return load(ARRIVEES_SQL, (FENETRE_H,))


def _arrivees(airport_id: int) -> pd.DataFrame:
    """Les dernières arrivées à cet aéroport."""
    toutes = _toutes_les_arrivees()
    return toutes[toutes["arrival_airport_id"] == airport_id].head(LIGNES)


@par_version
def _aeroports() -> pd.DataFrame:
    """Les grands aéroports qui remplissent le panneau."""
    vues = _toutes_les_arrivees()["arrival_airport_id"].value_counts()
    assez = vues[vues >= LIGNES].index
    tous = load(AEROPORTS_SQL)
    return tous[tous["airport_id"].isin(assez)].reset_index(drop=True)


def _nom(ligne) -> str:
    """Le nom court d'un aéroport, en lettres et non en HTML : « Toulouse » pour « Toulouse/Blagnac »."""
    return html.unescape(dessins.ville(ligne)).split("/")[0].strip()


def _volets(mot: str, largeur: int) -> str:
    """Un mot sur ses volets, un par lettre, complété de volets vides."""
    lettres = mot.upper()[:largeur].ljust(largeur)
    return "".join(f"<i>{html.escape(lettre.strip())}</i>" for lettre in lettres)


def panneau(airport_id: int, nom: str, lignes: Sequence[Sequence[str]]) -> str:
    """Le panneau. Un lecteur d'écran lit les mots entiers, l'œil lit les volets."""
    tete = "".join(f'<th scope="col">{titre}</th>' for titre, _ in COLONNES)
    corps = "".join(
        "<tr>"
        + "".join(
            f'<td><span class="lu">{html.escape(mot)}</span>'
            f'<span class="volets" aria-hidden="true">{_volets(mot, largeur)}</span></td>'
            for mot, (_, largeur) in zip(ligne, COLONNES, strict=True)
        )
        + "</tr>"
        for ligne in lignes
    )
    return (
        f'<div class="panneau" data-aeroport="{int(airport_id)}"><table>'
        f'<caption class="lu">Les dernières arrivées vues à {html.escape(nom)}</caption>'
        f"<thead><tr>{tete}</tr></thead><tbody>{corps}</tbody></table></div>"
    )


def render_arrivees() -> None:
    """Le panneau des arrivées de l'aéroport choisi."""
    try:
        aeroports = _aeroports()
    except duckdb.CatalogException:
        aeroports = pd.DataFrame()
    if aeroports.empty:
        st.html(
            '<section><h2>Les dernières arrivées</h2><p class="doux">Trop peu de vols '
            "reconstitués ces dernières 24 heures pour remplir le panneau.</p></section>"
        )
        return
    noms = {int(a.airport_id): f"{_nom(a)} ({a.airport_iata_code})" for a in aeroports.itertuples()}
    d_abord = aeroports.index[aeroports["airport_iata_code"] == D_ABORD]
    st.html(
        '<section><h2>Les derniers avions vus à l\'arrivée</h2><p class="doux">Choisissez un '
        "aéroport, le panneau se met à jour.</p></section>"
    )
    choisi = st.selectbox(
        "Aéroport d'arrivée",
        list(noms),
        index=int(d_abord[0]) if len(d_abord) else 0,
        format_func=noms.get,
        key="arrivees_aeroport",
        width=360,
    )
    vols = _arrivees(choisi)
    lignes = [
        (
            f"{vol.last_seen.tz_convert(dessins.PARIS):%H:%M}",
            vol.callsign.strip(),
            _nom(vol),
            vol.airline_name,
        )
        for vol in vols.itertuples()
    ]
    st.html(panneau(choisi, noms[choisi], lignes))
    st.caption(
        "Heure de Paris, au dernier relevé qui a vu l'avion en vol. Le ciel est relevé une fois "
        "par heure : les vols passés entre deux relevés manquent. La provenance est déduite "
        "des positions, pas d'un programme de vols."
    )
    st.components.v2.component("panneau_des_arrivees", js=client.lire("panneau.js"))(
        key="panneau_des_arrivees"
    )
