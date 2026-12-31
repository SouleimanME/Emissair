"""Un écart à la normale vient-il des avions ou des antennes ?

Fin décembre 2026, le site annonçait « Mumbai, 5,9 fois plus » : un récepteur
s'était allumé, le trafic n'avait pas bougé. Le modèle SQL tourne ici sur un petit ciel fabriqué, où
l'on sait ce qui s'est passé.
"""

from __future__ import annotations

import re
from pathlib import Path

import duckdb
import jinja2
import pandas as pd
import pytest

from emissair import ecarts
from emissair.agent import journal
from vues import accueil, dessins, du_jour

DBT = Path(__file__).parents[1] / "dbt" / "emissair"
JOUR = "date '2026-12-25'"  # constante, jamais une saisie

#: Un aéroport par cas : (part de ses vols qui volent ce jour-là, écart affiché).
CAS = {
    "FERME": (0.1, -0.95),  # une grève : les vols manquent partout
    "MUET": (1.0, -0.97),  # l'antenne se tait
    "NEUF": (1.0, 4.9),  # une antenne s'allume
    "FETE": (1.5, 0.6),  # vraiment plus de vols
    "MOITIE": (0.7, -0.8),
    "NEIGE": (0.6, 0.9),  # avions retenus au sol
    "EIDW": (1.0, -0.95),  # fermeture connue, quoi que disent ses vols
}


def _rendre(sql: str) -> str:
    """Le modèle, rendu sans dbt : `ref` devient un nom de table, `var` sa valeur par défaut."""
    macro = (DBT / "macros" / "geo.sql").read_text(encoding="utf-8")
    return (
        jinja2.Environment(autoescape=False)  # noqa: S701 - du SQL, pas du HTML
        .from_string(macro + sql)
        .render(config=lambda **_: "", ref=lambda nom: nom, var=lambda _, defaut=None: defaut)
    )


@pytest.fixture(scope="module")
def verdicts() -> dict[str, dict]:
    c = duckdb.connect()
    c.execute("create table cas (airport_id int, code text, part double, ecart double, n int)")
    for i, (code, (part, ecart)) in enumerate(CAS.items()):
        c.execute("insert into cas values (?, ?, ?, ?, 50)", [i, code, part, ecart])
    c.execute("insert into cas values (90, 'PETIT', 0.0, -0.9, 5)")
    c.execute(
        f"""
        create table fct_airport_daily_deviation as
        select airport_id, code as airport_icao_code, {JOUR} as jour, ecart as ecart_relatif,
               48.0 as latitude, 2.0 as longitude, true as est_inhabituel
        from cas
        union all select 0, 'FERME', {JOUR} - 20, -0.9, 48.0, 2.0, true;

        create table int_positions_near_airports as
        select airport_id, code || v as callsign, {JOUR} - j::int as ingest_date,
               true as is_on_ground, 0.0 as barometric_altitude_m
        from cas, range(2 * n) t(v), range(0, 29) u(j)
        -- Retenus au sol, les avions restent autour de l'aéroport sans voler.
        where v < n * if(j = 0, if(ecart > 0, greatest(part, 1), part), 1)
        union all  -- un avion de passage, haut dans le ciel, n'est pas un habitué
        select airport_id, 'PASSE' || v, {JOUR} - j::int, false, 11000.0
        from cas, range(100) t(v), range(0, 29) u(j);

        -- Chaque vol est vu à 1 100 km à chaque relevé ; le jour dit, une part seulement.
        create table fct_aircraft_positions as
        select code || v as callsign, {JOUR} - j::int as ingest_date, 38.0 as latitude,
               2.0 as longitude, 'world' as ingestion_region,
               ({JOUR} - j::int)::timestamp + to_hours(h::int) as snapshot_at
        from cas, range(2 * n) t(v), range(0, 29) u(j), range(24) w(h)
        where v < n * if(j = 0, part, 1)
        union all  -- près de l'aéroport : sous son antenne, donc hors du compte
        select code || v, {JOUR}, 48.5, 2.0, 'world', {JOUR}::timestamp + to_hours(h::int)
        from cas, range(n) t(v), range(24) w(h);
        """  # noqa: S608
    )
    c.execute(
        "create table fermetures_connues as select * from read_csv(?)",
        [str(DBT / "seeds" / "fermetures_connues.csv")],
    )
    modele = (DBT / "models" / "marts" / "fct_ecarts_verifies.sql").read_text(encoding="utf-8")
    lignes = c.execute(_rendre(modele)).df()
    assert not lignes.duplicated(["airport_id", "jour"]).any()
    return {ligne["airport_icao_code"]: ligne for ligne in lignes.to_dict("records")}


@pytest.mark.parametrize(
    ("code", "attendu"),
    [
        ("FERME", "confirme"),
        ("MUET", "antenne"),
        ("NEUF", "antenne"),
        ("FETE", "confirme"),
        ("MOITIE", "incertain"),
        ("NEIGE", "incertain"),
        ("EIDW", "confirme"),
        ("PETIT", "inverifiable"),
    ],
)
def test_le_verdict_suit_les_vols_pas_l_antenne(verdicts, code, attendu):
    assert verdicts[code]["verdict"] == attendu


def test_seuls_les_jours_recents_sont_verifies(verdicts):
    assert str(verdicts["FERME"]["jour"])[:10] == "2026-12-25"
    assert verdicts["MUET"]["indicatifs"] == 50, "les avions de passage ne sont pas des habitués"


def test_le_verdict_se_dit_en_une_phrase(verdicts):
    assert ecarts.verification(verdicts["EIDW"]) == (
        "Vérifié : l'aéroport ferme chaque 25 décembre."
    )
    assert "90\u00a0% moins nombreux" in ecarts.verification(verdicts["FERME"])
    assert "50\u00a0% plus nombreux" in ecarts.verification(verdicts["FETE"])
    assert ecarts.verification(verdicts["MUET"]).startswith("Écarté")
    # Un entrepôt publié avant le contrôle n'a pas de verdict : la page se tait.
    assert ecarts.verification({}) == ecarts.verification({"verdict": float("nan")}) == ""


def test_la_meteo_ne_renvoie_plus_vers_une_cause_inconnue():
    sans = {"meteo_connue": True, "ecart_relatif": -0.9, "presence_moyenne": 0.4}
    assert "couverture du réseau" in ecarts.constat(sans)
    verifie = {**sans, "verdict": "confirme", "ecart_vols": -0.9}
    assert ecarts.constat(verifie) == ecarts.verification(verifie)
    orage = {**verifie, "phenomene": "orages", "phenomene_debut_h": 3, "phenomene_fin_h": 5}
    assert "Orages" in ecarts.constat(orage)


def _semaine() -> pd.DataFrame:
    def ligne(numero, ville, vus, normale, verdict, genre="large_airport"):
        return {
            "airport_id": numero,
            "airport_iata_code": ville[:3].upper(),
            "airport_label": f"{ville} Airport",
            "airport_municipality": ville.split()[0],
            "airport_iso_country": "XX",
            "jour": pd.Timestamp("2026-12-25"),
            "presence_moyenne": vus,
            "presence_normale": normale,
            "score_ecart": -9.0,
            "airport_type": genre,
            "verdict": verdict,
            "ecart_vols": -0.9 if verdict == "confirme" else 0.01,
        }

    return pd.DataFrame(
        [
            ligne(1, "Mumbai", 14.0, 2.4, "antenne"),
            ligne(2, "Phoenix Deer Valley", 0.5, 3.4, "inverifiable", "medium_airport"),
            ligne(3, "Dublin", 0.4, 7.4, "confirme"),
        ]
    )


def test_la_page_ecarte_les_fausses_alertes_sans_les_cacher(monkeypatch):
    monkeypatch.setattr(
        du_jour, "_tous_les_ecarts", lambda: (_semaine(), pd.Timestamp("2026-12-29"))
    )
    montres, _ = du_jour.charger_ecarts()
    assert list(montres["airport_municipality"]) == ["Dublin", "Phoenix"]
    replies = du_jour._antennes(du_jour._ecartes())
    assert "1 fausse alerte écartée" in replies
    assert "Mumbai" in replies
    assert "101\u00a0%" in replies
    assert du_jour._antennes(pd.DataFrame()) == ""


def test_un_ecart_douteux_se_voit_sans_deplier():
    rangs = {
        e.airport_id: dessins.escadrille(e, pd.DataFrame())
        for e in _semaine().assign(jours=1).itertuples()
    }
    assert "non vérifié" in rangs[2]
    assert "non vérifié" not in rangs[3]


def test_un_aerodrome_ne_prend_pas_le_nom_de_la_ville():
    phoenix = next(e for e in _semaine().itertuples() if e.airport_id == 2)
    assert dessins.ville(phoenix) == "Phoenix Deer Valley"


@pytest.mark.parametrize(
    ("commune", "nom", "partagee", "attendu"),
    [
        ("London", "London Gatwick Airport (LGW)", True, "London Gatwick"),
        ("London", "London Heathrow Airport (LHR)", True, "London Heathrow"),
        ("Bangkok", "Don Mueang International Airport (DMK)", True, "Bangkok Don Mueang"),
        ("Paris (Orly, Val-de-Marne)", "Paris-Orly Airport (ORY)", True, "Paris-Orly"),
        ("Frankfurt am Main", "Frankfurt Main Airport (FRA)", True, "Frankfurt Main"),
        ("Dublin", "Dublin Airport (DUB)", False, "Dublin"),
        ("Dublin", "Dublin Airport (DUB)", None, "Dublin"),
    ],
)
def test_deux_grands_aeroports_d_une_ville_ne_portent_pas_le_meme_nom(
    commune, nom, partagee, attendu
):
    aeroport = pd.Series(
        {
            "airport_municipality": commune,
            "airport_label": nom,
            "airport_type": "large_airport",
            "ville_partagee": partagee,
        }
    )
    assert dessins.ville(aeroport) == attendu


def test_la_page_sait_quelles_villes_ont_plusieurs_grands_aeroports(monkeypatch):
    base = duckdb.connect()
    base.execute(
        """
        create schema marts;
        create table marts.dim_airport as
            select * from (values
                (1, 'large_airport', 'London', 'GB'), (2, 'large_airport', 'London', 'GB'),
                (3, 'large_airport', 'London', 'CA'), (4, 'large_airport', 'Dublin', 'IE'),
                (5, 'small_airport', 'Dublin', 'IE'),
                (6, 'large_airport', 'Paris (Orly, Val-de-Marne)', 'FR'),
                (7, 'large_airport', 'Paris (Roissy-en-France, Val-d''Oise)', 'FR')
            ) as t (airport_id, airport_type, municipality, iso_country);
        create table marts.fct_airport_daily_deviation as
            select airport_id, 'XXX' as airport_iata_code, 'X' as airport_label,
                   municipality as airport_municipality, iso_country as airport_iso_country,
                   date '2026-12-25' as jour, 1.0 as presence_moyenne, 9.0 as presence_normale,
                   -9.0 as score_ecart, true as est_inhabituel
            from marts.dim_airport;
        """
    )
    monkeypatch.setattr(du_jour, "load", lambda sql, params=(): base.execute(sql, params).df())
    ecarts_lus, _ = du_jour._tous_les_ecarts.__wrapped__()
    partagees = ecarts_lus.loc[ecarts_lus["ville_partagee"], "airport_id"]
    assert sorted(partagees) == [1, 2, 6, 7]


def test_l_accueil_n_annonce_qu_un_ecart_verifie(monkeypatch):
    semaine = du_jour._par_aeroport(_semaine())
    monkeypatch.setattr(accueil, "charger_ecarts", lambda: (semaine, None))
    assert accueil._porte_du_jour()[0].startswith("Dublin a vu 95")
    monkeypatch.setattr(accueil, "charger_ecarts", lambda: (semaine[semaine["doute"]], None))
    assert "sortent de l'ordinaire" in accueil._porte_du_jour()[0]
    monkeypatch.setattr(
        accueil, "charger_ecarts", lambda: (semaine.assign(verdict=None).iloc[[0]], None)
    )
    assert accueil._porte_du_jour()[0].startswith("Dublin a vu 95")


def test_le_journal_ne_lit_que_les_ecarts_verifies():
    sql = next(f.sql for f in journal.FAITS if f.id == "ecarts")
    assert re.search(r"fct_ecarts_verifies\s+where verdict = 'confirme'", sql)
