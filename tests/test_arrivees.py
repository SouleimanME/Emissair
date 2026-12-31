"""Le panneau des arrivées : ce qu'il montre, ce qu'il écarte, ce qu'il échappe."""

from __future__ import annotations

import re
from types import SimpleNamespace

import duckdb
import pytest

import client
from vues import arrivees, dessins

AEROPORTS = [
    (1, "CDG", "Charles de Gaulle International Airport", "large_airport", "Paris", "FR"),
    (2, "TLS", "Toulouse-Blagnac Airport", "large_airport", "Toulouse/Blagnac", "FR"),
    (3, "HHR", "Hawthorne Municipal Airport", "medium_airport", "Hawthorne", "US"),
    (4, "MXP", "Milan Malpensa International Airport", "large_airport", "Ferno (VA)", "IT"),
]


@pytest.fixture
def base(monkeypatch):
    """Un entrepôt de poche, lu par les vraies requêtes de la section."""
    c = duckdb.connect()
    c.execute("set TimeZone = 'UTC'")
    c.execute("create schema marts")
    c.execute(
        "create table marts.dim_airport (airport_id int, iata_code text, airport_label text, "
        "airport_type text, municipality text, iso_country text, has_scheduled_service boolean)"
    )
    c.executemany("insert into marts.dim_airport values (?, ?, ?, ?, ?, ?, true)", AEROPORTS)
    c.execute(
        "create table marts.dim_airline as select 'AFR' airline_icao, 'Air France' airline_name"
    )
    c.execute(
        "create table marts.fct_flights (callsign text, last_seen timestamptz, "
        "departure_airport_id int, arrival_airport_id int, depart_methode text)"
    )
    monkeypatch.setattr(arrivees, "load", lambda sql, params=(): c.execute(sql, list(params)).df())

    def voler(indicatif, il_y_a_h, depart, arrivee, methode="sol"):
        c.execute(
            "insert into marts.fct_flights values "
            "(?, timestamptz '2026-12-31 18:43:00+00' - to_hours(?), ?, ?, ?)",
            [indicatif, il_y_a_h, depart, arrivee, methode],
        )

    # `par_version` garde les résultats d'un entrepôt : ici, chaque test a le sien.
    monkeypatch.setattr(arrivees, "_toutes_les_arrivees", arrivees._toutes_les_arrivees.__wrapped__)
    return SimpleNamespace(
        voler=voler, arrivees=arrivees._arrivees, aeroports=arrivees._aeroports.__wrapped__
    )


def test_les_plus_recentes_d_abord_et_pas_plus_de_huit(base):
    for h in range(12):
        base.voler(f"AFR{h}", h, 2, 1)
    assert list(base.arrivees(1)["callsign"]) == [f"AFR{h}" for h in range(arrivees.LIGNES)]


def test_ce_qui_n_est_pas_une_arrivee_sure_n_est_pas_affiche(base):
    base.voler("AFR1", 0, 2, 1)
    base.voler("AFR2", 1, 3, 1, "escale")  # le petit terrain voisin du vrai
    base.voler("AFR3", 1, 3, 1, "sol")
    base.voler("AFR4", 1, 1, 1)  # un tour de piste
    base.voler("FGXYZ", 1, 2, 1)  # aucune compagnie : un avion privé
    base.voler("AFR5", 30, 2, 1)  # avant-hier : l'heure seule tromperait
    assert set(base.arrivees(1)["callsign"]) == {"AFR1", "AFR3"}


def test_un_aeroport_n_est_propose_que_s_il_remplit_le_panneau(base):
    for h in range(arrivees.LIGNES):
        base.voler(f"AFR{h}", h, 2, 1)
        if h:
            base.voler(f"AFR9{h}", h, 1, 2)
    assert list(base.aeroports()["airport_iata_code"]) == ["CDG"]


def test_les_noms_sont_ceux_qu_on_lit_en_aerogare():
    def nom(iata, commune):
        return arrivees._nom(
            SimpleNamespace(airport_iata_code=iata, airport_municipality=commune, airport_label="X")
        )

    assert nom("TLS", "Toulouse/Blagnac") == "Toulouse"
    assert nom("MXP", "Ferno (VA)") == "Milan Malpensa"
    assert nom("BSL", "Bâle / Mulhouse") == "Bâle"
    assert nom("NLU", "L'Aquila") == "L'Aquila", "une apostrophe reste une seule lettre"


def test_la_table_des_villes_vaut_pour_tout_le_site():
    malpensa = SimpleNamespace(
        airport_iata_code="MXP", airport_municipality="Ferno (VA)", airport_label="X"
    )
    assert dessins.ville(malpensa) == "Milan Malpensa"


def test_un_volet_par_lettre_et_rien_qui_s_execute():
    lignes = [("12:44", "AFR1", "<img src=x>", "Air & Cie")]
    page = arrivees.panneau(1, "<b>Paris</b>", lignes)
    assert "<img" not in page and "<b>" not in page
    largeur = sum(n for _, n in arrivees.COLONNES)
    assert page.count("<i>") == largeur
    assert "<i>&lt;</i><i>I</i><i>M</i>" in page
    # L'oreille entend des mots, pas cinquante lettres.
    assert '<span class="lu">Air &amp; Cie</span>' in page
    assert page.count('aria-hidden="true"') == len(arrivees.COLONNES)


def test_la_feuille_de_style_connait_le_nombre_de_volets():
    css = client.lire("rubriques.css")
    grand, petit = (int(n) for n in re.findall(r"--volets:(\d+)", css))
    heure, vol, provenance, compagnie = (n for _, n in arrivees.COLONNES)
    assert grand == heure + vol + provenance + compagnie
    caches = provenance - 14
    assert petit == heure + vol + provenance - caches


def test_rien_ne_bascule_sans_un_geste():
    """L'ecran est calme a l'arrivee, et pour qui reduit les animations."""
    js = client.lire("panneau.js")
    assert "if (aeroport !== null && !calme()) basculer(volets);" in js
    assert "prefers-reduced-motion: reduce" in js
