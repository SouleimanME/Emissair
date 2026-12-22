"""La flotte : compagnies, constructeurs, âge et modèles des appareils."""

from __future__ import annotations

import re

import streamlit as st

import recherche
from socle.entrepot import load
from socle.texte import nombre, pourcent
from vues import dessins
from vues.dessins import Barre
from vues.filtres import active_filters

#: Une flotte n'est comparée qu'avec assez d'appareils dont l'année est connue.
APPAREILS_DATES_MIN = 25

#: Formes juridiques que la base aéronefs colle au nom du constructeur.
_RAISON_SOCIALE = re.compile(
    r"\s+(aircraft|aviation|design|aerospace)?\s*(corp(oration)?|inc|ltd|company|co)\b.*$",
    re.IGNORECASE,
)


def nom_du_modele(constructeur, code: str) -> str:
    """« Cirrus SR22 », pas « Cirrus Design Corp SR22 »."""
    if not isinstance(constructeur, str):
        return code
    return f"{_RAISON_SOCIALE.sub('', constructeur).strip()} {code}"


def render_fleet() -> None:
    """Compagnies par aéroport, constructeurs, âge des flottes, modèles."""
    aeroports = load(
        """
        select airport_iata_code as code, any_value(airport_label) as nom
        from marts.fct_airline_airport_activity
        where airline_name is not null and airport_iata_code is not null
        group by code
        order by sum(distinct_aircraft) desc
        limit 12
        """
    )
    if aeroports.empty:
        st.info("Les compagnies apparaîtront avec la prochaine mise à jour de l'entrepôt.")
        return
    gauche, droite = st.columns(2, gap="large")
    with gauche:
        _compagnies(dict(zip(aeroports["code"], aeroports["nom"], strict=True)))
    with droite:
        _constructeurs()
    _ages()
    _modeles()


def _compagnies(aeroports: dict[str, str]) -> None:
    st.html("<h2>Qui fréquente cet aéroport</h2>")
    code = st.selectbox(
        "Aéroport", list(aeroports), format_func=aeroports.get, key="flotte_aeroport"
    )
    ici = load(
        """
        select airline_name, sum(distinct_aircraft) as avions
        from marts.fct_airline_airport_activity
        where airport_iata_code = ? and airline_name is not null
        group by airline_name
        order by avions desc, airline_name
        """,
        (code,),
    )
    total = max(float(ici["avions"].sum()), 1)
    choisie = active_filters().get("airline_name")
    st.html(
        dessins.classement(
            [
                Barre(
                    c.airline_name,
                    float(c.avions),
                    pourcent(c.avions / total),
                    ton="" if recherche.correspond(c.airline_name, choisie) else "bleu",
                )
                for c in ici.head(8).itertuples()
            ],
            "Part des avions vus, par compagnie",
        )
    )


def _constructeurs() -> None:
    # Les positions des appareils d'une compagnie, donc le trafic commercial :
    # compter les appareils donnerait la tête aux Cessna, nombreux et peu en vol.
    parts = load(
        """
        select a.manufacturer_group as constructeur, count(*) as positions
        from marts.fct_aircraft_positions as p
        join marts.dim_aircraft as a using (aircraft_icao24)
        where a.manufacturer_group <> 'Inconnu' and a.airline_name is not null
        group by constructeur
        order by constructeur = 'Autre', positions desc
        """
    )
    total = max(float(parts["positions"].sum()), 1)
    duopole = parts.loc[parts["constructeur"].isin(["Airbus", "Boeing"]), "positions"].sum()
    choisi = active_filters().get("manufacturer_group")
    st.html(
        f"<h2>Boeing et Airbus font {100 * duopole / total:.0f}\u00a0% du trafic commercial</h2>"
        '<p class="doux">Part des positions relevées, pour les appareils rattachés à une '
        "compagnie.</p>"
        + dessins.classement(
            [
                Barre(
                    "Autres constructeurs" if c.constructeur == "Autre" else c.constructeur,
                    float(c.positions),
                    pourcent(c.positions / total),
                    ton="gris" if choisi and c.constructeur != choisi else "",
                )
                for c in parts.itertuples()
            ],
            "Part du trafic commercial, par constructeur",
        )
    )


def _ages() -> None:
    ages = load(
        """
        select airline_name as compagnie, count(*) as appareils,
               extract(year from current_date) - avg(built_year) as age
        from marts.dim_aircraft
        where airline_name is not null and built_year is not null
        group by compagnie
        having count(*) >= ?
        order by age desc, compagnie
        """,
        (APPAREILS_DATES_MIN,),
    )
    if len(ages) < 12:
        return
    fort = float(ages["age"].max())

    def liste(lignes, ton: str, legende: str) -> str:
        barres = [
            Barre(a.compagnie, float(a.age), f"{a.age:.0f} ans", f"{a.appareils} appareils", ton)
            for a in lignes.itertuples()
        ]
        return dessins.classement(barres, legende, fort)

    st.html(
        f"<section><h2>De {ages['age'].min():.0f} à {fort:.0f} ans, l'âge moyen d'une flotte</h2>"
        '<p class="doux">Le fret et le régional prolongent des avions que les autres ont quittés. '
        f"L'année de construction n'est connue que pour la moitié des appareils ; {len(ages)} "
        f"compagnies en ont au moins {APPAREILS_DATES_MIN} datés.</p>"
        '<div class="paire"><div><h3>Les plus anciennes</h3>'
        f"{liste(ages.head(6), 'alerte', 'Flottes les plus anciennes')}</div>"
        "<div><h3>Les plus récentes</h3>"
        f"{liste(ages.tail(6).iloc[::-1], 'bon', 'Flottes les plus récentes')}</div></div></section>"
    )


def _modeles() -> None:
    modeles = load(
        """
        select aircraft_type as code, mode(manufacturer) as constructeur, count(*) as appareils
        from marts.dim_aircraft
        where aircraft_type is not null
        group by code
        order by appareils desc, code
        limit 10
        """
    )
    if modeles.empty:
        return
    barres = [
        Barre(nom_du_modele(m.constructeur, m.code), m.appareils, nombre(m.appareils), ton="bleu")
        for m in modeles.itertuples()
    ]
    st.html(
        f"<section><h2>{dessins.texte(barres[0].nom)}, le modèle le plus vu</h2>"
        '<p class="doux">Appareils différents depuis le début de la collecte, aviation légère '
        "comprise.</p>"
        f"{dessins.classement(barres, 'Appareils par modèle')}</section>"
    )
