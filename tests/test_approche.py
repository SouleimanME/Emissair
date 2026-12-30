"""L'approche en 3D : les aéroports, le plan de descente retrouvé, la scène."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("pydeck")
pytest.importorskip("streamlit")

from test_relief import _brut, _calques, _textes
from vues import approche, relief


def test_les_aeroports_ne_gardent_que_des_codes_iata_sains(monkeypatch):
    brut = pd.DataFrame(
        {
            "code": ["LFPG", "XXXX"],
            "iata": ["CDG", "<b>"],
            "ville": ["Paris (Roissy-en-France, Val-d'Oise)", "Ailleurs"],
            "lat": [49.0, 1.0],
            "lon": [2.5, 1.0],
            "altitude_ft": [392, 0],
            "arrivees": [100, 50],
        }
    )
    monkeypatch.setattr(approche, "load", lambda sql, params=(): brut)
    liste = approche.aeroports.__wrapped__()
    assert liste["code"].tolist() == ["LFPG"] and liste["libelle"].tolist() == ["Paris CDG"]


def _finales(axes, n=200, graine=0):
    """Des arrivées vers l'ouest sur des axes (écart latéral, toucher, pente)."""
    rng = np.random.default_rng(graine)
    xs, ys, hs, caps = [], [], [], []
    for lateral, toucher, pente in axes:
        # Cap 270 : on avance vers l'ouest ; « le long » vaut -x, « latéral » vaut y.
        le_long = rng.uniform(-20, toucher - 0.5, n)
        xs.append(-le_long)
        ys.append(np.full(n, lateral) + rng.normal(0, 0.05, n))
        hs.append(np.tan(np.radians(pente)) * (toucher - le_long) + rng.normal(0, 0.03, n))
        caps.append(270 + rng.normal(0, 1.5, n))
    return (np.concatenate(v) for v in (xs, ys, hs, caps))


def test_l_ajustement_retrouve_deux_pistes_paralleles_et_leur_pente():
    x, y, h, cap = _finales([(2.7, -1.0, 3.0), (-0.9, -4.0, 2.9)])
    plans = approche.ajuster_axes(x, y, h, cap)
    assert len(plans["axes"]) == 2
    par_cote = sorted(plans["axes"], key=lambda a: a["y"])
    assert [a["pente"] for a in par_cote] == pytest.approx([2.9, 3.0], abs=0.05)
    # Le toucher : 4 km et 1 km à l'est, sur chaque axe.
    assert [a["x"] for a in par_cote] == pytest.approx([4.0, 1.0], abs=0.25)
    assert [a["y"] for a in par_cote] == pytest.approx([-0.9, 2.7], abs=0.05)
    assert par_cote[0]["cap"] == pytest.approx(270, abs=0.5)
    assert plans["ecart_m"] == pytest.approx(30, abs=10)


def test_l_ajustement_ecarte_l_aeroport_voisin_et_les_pentes_absurdes():
    # Un axe à 8 km sur le côté (un autre aéroport), un autre à 7° (pas un ILS).
    x, y, h, cap = _finales([(0.0, -2.0, 3.0), (8.0, -2.0, 3.0), (-3.0, -2.0, 7.0)])
    plans = approche.ajuster_axes(x, y, h, cap)
    assert [round(a["y"]) for a in plans["axes"]] == [0]


def test_trop_peu_d_arrivees_ne_dessinent_aucun_plan():
    x, y, h, cap = _finales([(0.0, -2.0, 3.0)], n=10)
    assert approche.ajuster_axes(x, y, h, cap) is None


AEROPORTS = pd.DataFrame(
    {
        "code": ["LFPG"],
        "iata": ["CDG"],
        "libelle": ["Paris CDG"],
        "lat": [49.0],
        "lon": [2.5],
        "altitude_ft": [0],
        "arrivees": [10],
    }
)


def test_les_pistes_lisent_les_finales_autour_de_l_aeroport(monkeypatch):
    vus = []
    x, y, h, cap = _finales([(0.0, -2.0, 3.0)])
    lon = 2.5 + x / (relief.KM_PAR_DEGRE * math.cos(math.radians(49.0)))
    brut = pd.DataFrame(
        {"lon": lon, "lat": 49.0 + y / relief.KM_PAR_DEGRE, "alt": h * 1000, "cap": cap}
    )

    def charger(sql, params=()):
        vus.append((sql, params))
        return brut

    monkeypatch.setattr(approche, "aeroports", lambda: AEROPORTS)
    monkeypatch.setattr(approche, "load", charger)
    plans = approche.pistes.__wrapped__("LFPG")
    assert plans["pente"] == pytest.approx(3.0, abs=0.05)
    assert vus == [(approche.FINALES_SQL, approche.boite(49.0, 2.5, approche.FINALE_KM + 2))]
    assert approche.pistes.__wrapped__("ZZZZ") is None


def test_le_plan_de_descente_monte_a_la_pente_dilatee():
    axe = {"cap": 270.0, "pente": 3.0, "x": 1.0, "y": 0.0}
    plan = approche.plan_de_descente(axe, longueur=10)
    attendu = 10 * math.tan(math.radians(3)) * approche.DILATATION_APPROCHE
    assert plan["haut"] == pytest.approx(attendu)
    # Vers l'ouest, le plan s'étend vers l'est, derrière le point de toucher.
    assert plan["bout"] == pytest.approx([11.0, 0.0, attendu], abs=1e-3)
    assert plan["trace"][0] == [1.0, 0.0, 0]


def test_la_scene_de_l_approche_montre_avions_et_plans(monkeypatch):
    voisins = pd.DataFrame({"iata": ["CDG", "<i>"], "lat": [49.0, 49.0], "lon": [2.5, 2.5]})
    monkeypatch.setattr(approche, "aeroports", lambda: AEROPORTS)
    monkeypatch.setattr(approche, "load", lambda sql, params=(): voisins)
    plans = {
        "axes": [{"cap": 270.0, "pente": 2.9, "x": 1.0, "y": 0.0, "n": 300, "ecart_m": 40}],
        "n": 300,
        "pente": 2.9,
        "ecart_m": 40,
    }
    avions = relief.preparer(_brut(), 2.5, 49.0)
    carte = approche.scene_approche("LFPG", avions, plans, "biais", (1180, 560))
    description, calques = _calques(carte)
    assert description["views"][0]["orthographic"] is False
    # Les arrivées filent de gauche à droite : la caméra regarde l'axe de côté.
    assert description["initialViewState"]["rotationOrbit"] == pytest.approx(270 - 90 - 38)
    assert calques["plans"]["_full3d"] is True
    # Sans sa maquette encore écrite, l'A320 prend celle de sa catégorie : la sienne.
    assert "avions_A320" in calques
    # Un gabarit fixe : les valeurs n'y entrent que comme texte.
    assert carte._tooltip["html"] == "<b>{vol}</b><br/>{detail}<br/>{mesures}"
    assert _textes(calques, "reperes") == ["10 km", "20 km", "30 km", "CDG", "2,9°"]
    # De côté, les distances s'empileraient sur l'aéroport.
    _, calques = _calques(approche.scene_approche("LFPG", avions, None, "cote", (1180, 560)))
    assert _textes(calques, "reperes") == ["CDG"] and "plans" not in calques


def test_les_requetes_lient_leurs_valeurs():
    for requete in (approche.FINALES_SQL, approche.VOISINS_SQL):
        assert "?" in requete and "{" not in requete
    # La liste des aéroports ne prend aucune valeur : rien à y insérer.
    assert "?" not in approche.AEROPORTS_SQL and "{" not in approche.AEROPORTS_SQL
