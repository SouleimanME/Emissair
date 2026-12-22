"""Ce qui rend le tableau de bord rapide, tenu par des tests.

Mesure sur le site en ligne avant ces regles : 6,5 s de calcul et 8,7 Mo recus
par visite, dont 5 Mo pour la seule carte et sept onglets calcules pour un vu.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from socle import entrepot, theme
from vues import composition, fond, radar

DEPOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Les requetes : une fois par version de l'entrepot
# ---------------------------------------------------------------------------
@pytest.fixture
def fichier(tmp_path, monkeypatch):
    chemin = tmp_path / "service.duckdb"
    chemin.write_bytes(b"v1")
    monkeypatch.setattr(entrepot, "SETTINGS", SimpleNamespace(resolved_duckdb_path=chemin))
    entrepot._garder.clear()
    yield chemin
    entrepot._garder.clear()


def test_un_calcul_n_est_refait_que_pour_un_nouvel_entrepot(fichier):
    faits = []

    @entrepot.par_version
    def calcul(x):
        faits.append(x)
        return x * 2

    assert [calcul(1), calcul(1), calcul(2)] == [2, 2, 4]
    assert faits == [1, 2]
    stat = fichier.stat()
    os.utime(fichier, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
    assert calcul(1) == 2
    assert faits == [1, 2, 1], "un nouvel entrepot doit etre relu"


def test_deux_calculs_ne_se_confondent_pas(fichier):
    @entrepot.par_version
    def un(x):
        return ("un", x)

    @entrepot.par_version
    def deux(x):
        return ("deux", x)

    assert (un(1), deux(1)) == (("un", 1), ("deux", 1))


def test_une_erreur_n_est_pas_gardee(fichier):
    reponses = [OSError("verrou"), "lu"]

    @entrepot.par_version
    def calcul():
        reponse = reponses.pop(0)
        if isinstance(reponse, Exception):
            raise reponse
        return reponse

    with pytest.raises(OSError, match="verrou"):
        calcul()
    assert calcul() == "lu"


# ---------------------------------------------------------------------------
# La carte : le strict necessaire par avion
# ---------------------------------------------------------------------------
def _releve(n: int) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "longitude": [2.123456789] * n,
            "latitude": [48.987654321] * n,
            "heading_deg": [None, *[181.6] * (n - 1)],
            "flight_phase": ["cruise"] * n,
            "callsign": [None, *["AFR470"] * (n - 1)],
            "origin_country": [None, *["France"] * (n - 1)],
            "aircraft_icao24": ["3944ed"] * n,
            "barometric_altitude_ft": [None, *[35000.0] * (n - 1)],
            "ground_speed_kt": [None, *[450.4] * (n - 1)],
        }
    )


def _interdit(constante):
    raise ValueError(constante)


def test_la_carte_pese_moins_de_200_octets_par_avion():
    n = 1000
    calque = radar._calque_avions(radar._donnees_du_calque(_releve(n)))
    texte = fond.Carte(layers=[calque]).to_json()
    # `parse_constant` : un NaN ferait disparaitre la carte dans le navigateur.
    lu = json.loads(texte, parse_constant=_interdit)["layers"][0]
    assert len(texte.encode()) / n < 200
    assert lu["data"][0]["vol"] == "(sans indicatif)"
    assert (lu["data"][0]["alt"], lu["data"][0]["pays"]) == ("-", None)
    assert lu["data"][1] == {
        "lon": 2.1235,
        "lat": 48.9877,
        "cap": -182,
        "encre": list(radar.rgb_phases().get("cruise", (150, 160, 180))),
        "vol": "AFR470",
        "pays": "France",
        "phase": radar.phase_label("cruise"),
        "icao": "3944ed",
        "alt": "35\u00a0000\u00a0ft",
        "vit": "450\u00a0kt",
    }
    assert lu["getIcon"] == f"@@='{fond.ICON_NAME}'", "une constante, pas un champ par avion"


def test_l_infobulle_et_le_clic_lisent_des_champs_transmis():
    champs = set(radar._donnees_du_calque(_releve(2)).columns)
    assert set(re.findall(r"\{(\w+)\}", radar._infobulle()["html"])) <= champs
    assert "icao" in champs, "avion_choisi lit l'adresse OACI de l'objet clique"


# ---------------------------------------------------------------------------
# Les pages : on retrouve chacune comme on l'a laissee
# ---------------------------------------------------------------------------
@pytest.fixture
def page_seule(monkeypatch):
    """`composition._corps` sans entrepot, ni adresse, ni pied de page."""
    for nom, reponse in {
        "schema_drift": [],
        "version_des_donnees": 1,
        "dernier_releve": pd.Timestamp("2026-12-22", tz="UTC"),
        "tenir_le_lien": None,
        "finir_la_page": None,
    }.items():
        monkeypatch.setattr(composition, nom, lambda reponse=reponse: reponse)
    return AppTest.from_function(_une_page)


def _une_page() -> None:
    import streamlit as st

    from vues import composition

    def reglage():
        st.segmented_control("Categorie", ["a", "b"], key="categorie_carbone")

    composition._corps(
        (composition.Section("Reglage", reglage),) if st.session_state["ici"] else ()
    )


def test_un_reglage_survit_au_passage_par_une_autre_page(page_seule):
    page = page_seule
    page.session_state["ici"] = True
    page.run()
    page.button_group[0].set_value("b").run()
    page.session_state["ici"] = False
    page.run()
    page.session_state["ici"] = True
    page.run()
    assert not page.exception
    assert page.session_state["categorie_carbone"] == "b"


def test_quitter_la_carte_ne_ferme_pas_la_fiche_ouverte(page_seule):
    page = page_seule
    page.session_state["ici"] = False
    page.session_state["page_ouverte"] = "Carbone"
    page.session_state["avion_choisi"] = "3944ed"
    page.session_state["_clic_carte"] = ("carte_x", "3944ed")
    page.run()
    assert "_clic_carte" not in page.session_state
    assert page.session_state["avion_choisi"] == "3944ed"


def test_hors_de_la_carte_le_direct_ne_relance_rien(monkeypatch):
    """Le direct affiche n'avance plus : comparer relancerait la page chaque minute."""
    etat = {"version_affichee": 1, "page_ouverte": "Carbone", "direct_affiche": None}
    monkeypatch.setattr(composition, "st", SimpleNamespace(session_state=etat))
    monkeypatch.setattr(composition, "gardien", lambda: SimpleNamespace(passer=lambda: None))
    monkeypatch.setattr(composition, "assurer_entrepot", lambda: None)
    monkeypatch.setattr(composition, "version_des_donnees", lambda: 1)
    monkeypatch.setattr(composition, "lire_le_direct", lambda: pytest.fail("direct interroge"))
    composition.veiller_les_donnees()


# ---------------------------------------------------------------------------
# Le premier affichage
# ---------------------------------------------------------------------------
def test_la_feuille_de_style_arrive_avec_le_premier_composant(monkeypatch):
    """Dans un `st.markdown`, elle attendait 430 Ko de modules : la page sautait."""
    poses = []

    def composant(nom, **reglages):
        poses.append((nom, reglages))
        return lambda **_: None

    faux = SimpleNamespace(
        components=SimpleNamespace(v2=SimpleNamespace(component=composant)),
        markdown=lambda *_a, **_k: pytest.fail("feuille de style dans un texte"),
    )
    monkeypatch.setattr(theme, "st", faux)
    monkeypatch.setattr(theme, "mode_nuit", lambda: False)
    theme.poser_le_theme()
    [(nom, reglages)] = poses
    assert nom == "sonde_theme"
    assert theme.THEME_CSS in reglages["css"]
    assert reglages["isolate_styles"] is False, "isolee, elle ne toucherait pas la page"


def test_les_echanges_sont_compresses():
    reglages = tomllib.loads((DEPOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert reglages["server"]["enableWebsocketCompression"] is True
