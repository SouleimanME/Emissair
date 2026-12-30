"""Le ciel en relief : la géométrie, les règles lues dans les données, les scènes."""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest

pytest.importorskip("pydeck")
pytest.importorskip("streamlit")

from vues import relief


def test_la_projection_compte_en_kilometres():
    assert relief.projeter(2.0, 48.0, 2.0, 48.0) == (0.0, 0.0)
    x, y = relief.projeter(3.0, 49.0, 2.0, 48.0)
    assert y == pytest.approx(111.32)
    assert x == pytest.approx(111.32 * math.cos(math.radians(48)))


@pytest.mark.parametrize(
    ("cap", "axe", "impair"),
    [
        (90, 0, True),
        (179.9, 0, True),
        (180, 0, False),
        (359, 0, False),
        # La France : vers le sud en impair, vers le nord en pair.
        (90, 90, True),
        (180, 90, True),
        (269.9, 90, True),
        (270, 90, False),
        (0, 90, False),
        (45, 90, False),
    ],
)
def test_le_demi_cercle_des_niveaux_impairs(cap, axe, impair):
    assert bool(relief.dans_le_demi_cercle(cap, axe)) is impair


@pytest.mark.parametrize(
    ("cap", "texte"),
    [
        (0, "face au nord"),
        (359, "face au nord"),
        (90, "face à l'est"),
        (225, "face au sud-ouest"),
        (270, "face à l'ouest"),
    ],
)
def test_la_direction_se_dit_en_francais(cap, texte):
    assert relief.direction(cap) == texte


def test_le_sens_d_atterrissage_est_le_cap_le_plus_frequent():
    caps = pd.Series([268, 270, 272, 275] * 10 + [90] * 10)
    sens = relief.sens_d_atterrissage(caps)
    assert sens["cap"] == 270 and sens["part"] == pytest.approx(0.8) and sens["n"] == 50


def test_le_sens_d_atterrissage_passe_le_nord_sans_se_couper():
    sens = relief.sens_d_atterrissage(pd.Series([355, 0, 5] * 12))
    assert sens["cap"] == 0 and sens["part"] == 1


def test_trop_peu_d_arrivees_ne_disent_rien():
    assert relief.sens_d_atterrissage(pd.Series([270] * 29)) is None


def test_le_cadrage_suit_la_taille_de_l_ecran_et_l_angle():
    boite = (1000.0, 800.0, 600.0)
    assert relief.cadrage("cote", boite, (1200, 560)) > relief.cadrage("cote", boite, (350, 320))
    # De dessus, c'est la profondeur qui compte ; de côté, la hauteur.
    dessus = relief.cadrage("dessus", boite, (2000, 400))
    assert dessus == pytest.approx(math.log2(400 / (800 * 1.12)), abs=1e-6)
    cote = relief.cadrage("cote", boite, (5000, 400))
    e = math.radians(relief.ANGLES["cote"][1])
    hauteur_vue = 800 * math.sin(e) + 600 * math.cos(e)
    assert cote == pytest.approx(math.log2(400 / (hauteur_vue * 1.12)), abs=1e-6)


def test_les_niveaux_s_ecrivent_a_droite_de_l_image():
    assert relief.coin_a_droite("cote", 500, 400)[0] == 500
    assert relief.coin_a_droite("biais", 500, 400) == (500, 400)
    # La France est vue de l'est, le nord à droite.
    assert relief.coin_a_droite("cote", 500, 400, base=-90)[1] == 400


def test_les_altitudes_s_ecrivent_en_metres_sans_se_couper():
    assert relief.altitude_m(35) == "10\u00a0700\u00a0m"
    assert relief.altitude_m(29) == "8\u00a0800\u00a0m"


def _positions(n: int, axe: int, conformes: float) -> pd.DataFrame:
    """`n` positions dont une part `conformes` volent à l'étage de leur direction."""
    lignes = []
    for i in range(n):
        cap = (axe + 45) % 360 if i % 2 else (axe + 225) % 360  # impair, puis pair
        ok = i < n * conformes
        impair = bool(i % 2)
        niveau = 35 if impair == ok else 36
        lignes.append({"lon": 2.0, "lat": 47.0, "ft": niveau * 1000, "cap": cap})
    return pd.DataFrame(lignes)


def test_les_etages_mesurent_la_conformite_et_plafonnent_les_points(monkeypatch):
    vus = []

    def charger(sql, params=()):
        vus.append((sql, params))
        return _positions(200, 90, 0.9)

    monkeypatch.setattr(relief, "load", charger)
    scene, conformite = relief.etages.__wrapped__("France", 50)
    assert conformite == pytest.approx(0.9)
    assert len(scene) == 50 and set(scene["s"]) == {0, 1}
    region = relief.REGIONS["France"]
    assert vus == [(relief.ETAGES_SQL, (region.sud, region.nord, region.ouest, region.est))]


def test_une_region_sans_croisiere_ne_conclut_rien(monkeypatch):
    monkeypatch.setattr(relief, "load", lambda sql, params=(): pd.DataFrame())
    scene, conformite = relief.etages.__wrapped__("France", 50)
    assert scene.empty and conformite is None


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
    monkeypatch.setattr(relief, "load", lambda sql, params=(): brut)
    liste = relief.aeroports.__wrapped__()
    assert liste["code"].tolist() == ["LFPG"] and liste["libelle"].tolist() == ["Paris CDG"]


def test_les_couloirs_trient_les_phases_et_lisent_la_finale(monkeypatch):
    liste = pd.DataFrame(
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
    finale = [{"lon": 2.6, "lat": 49.0, "alt": 500, "cap": 270, "phase": "descente"}] * 40
    autres = [
        {"lon": 2.4, "lat": 49.0, "alt": 800, "cap": 90, "phase": "montee"},
        {"lon": 2.5, "lat": 49.2, "alt": 1500, "cap": 0, "phase": "croisiere"},
        # Hors du rayon de 45 km : écartée.
        {"lon": 3.4, "lat": 49.0, "alt": 1500, "cap": 0, "phase": "croisiere"},
    ]
    vus = []

    def charger(sql, params=()):
        vus.append(params)
        return pd.DataFrame(finale + autres)

    monkeypatch.setattr(relief, "aeroports", lambda: liste)
    monkeypatch.setattr(relief, "load", charger)
    scene, sens = relief.couloirs.__wrapped__("LFPG", 1000)
    assert sens == {"cap": 270, "part": 1.0, "n": 40}
    assert len(scene) == 42 and set(scene["p"]) == {0, 1, 2}
    assert vus[0][0] == relief.PLAFOND_M  # plafond au-dessus d'un terrain au niveau de la mer


def test_un_aeroport_inconnu_ne_dessine_rien(monkeypatch):
    monkeypatch.setattr(relief, "aeroports", lambda: pd.DataFrame({"code": ["LFPG"]}))
    scene, sens = relief.couloirs.__wrapped__("ZZZZ", 1000)
    assert scene.empty and sens is None


def _calques(carte) -> dict:
    description = json.loads(carte.to_json())
    return description, {c.get("id", c["@@type"]): c for c in description["layers"]} | {
        c["@@type"]: c for c in description["layers"] if c["@@type"] != "TextLayer"
    }


def _textes(calques: dict, nom: str) -> list[str]:
    return [d["t"] for d in calques[nom]["data"]] if nom in calques else []


def test_la_scene_des_etages_est_une_orbite_orthographique():
    scene = pd.DataFrame({"x": [0.0, 10.0], "y": [0.0, 5.0], "z": [3.0, 4.0], "s": [1, 0]})
    description, calques = _calques(relief.scene_etages("France", scene, "cote", (1180, 560)))
    assert description["views"] == [
        {"@@type": "OrbitView", "controller": True, "orthographic": True}
    ]
    assert description["initialViewState"]["rotationX"] == relief.ANGLES["cote"][1]
    texte = calques["niveaux"]
    # Une liste de polices nue serait évaluée comme une expression, et le
    # calque de texte disparaîtrait sans erreur.
    assert texte["fontFamily"] == "Archivo, system-ui, sans-serif"
    # Sans jeu de caractères déduit des textes, les flèches ne s'affichent pas.
    assert texte["characterSet"] == "auto"
    # En France, le nord est à droite : les niveaux impairs (vers le sud) vont à gauche.
    assert _textes(calques, "niveaux")[:2] == ["← 8\u00a0800\u00a0m", "→ 9\u00a0100\u00a0m"]
    # Vus de l'est, l'est et l'ouest tomberaient au milieu de l'image.
    assert set(_textes(calques, "cardinaux")) == {"Sud", "Nord"}
    impair, pair = relief.rgb(relief.IMPAIR), relief.rgb(relief.PAIR)
    assert calques["PointCloudLayer"]["getColor"] == f"@@=s ? {list(impair)} : {list(pair)}"


def test_vus_de_dessus_les_niveaux_ne_s_ecrivent_pas():
    scene = pd.DataFrame({"x": [0.0], "y": [0.0], "z": [3.0], "s": [1]})
    _, calques = _calques(relief.scene_etages("France", scene, "dessus", (1180, 560)))
    assert "niveaux" not in calques
    assert set(_textes(calques, "cardinaux")) == {"Nord", "Sud", "Est", "Ouest"}


def test_aux_etats_unis_l_est_est_a_droite():
    scene = pd.DataFrame({"x": [0.0], "y": [0.0], "z": [3.0], "s": [1]})
    _, calques = _calques(relief.scene_etages("Est des États-Unis", scene, "cote", (1180, 560)))
    assert _textes(calques, "niveaux")[0].startswith("→")
    assert set(_textes(calques, "cardinaux")) == {"Est", "Ouest"}


def test_la_scene_des_couloirs_n_ecrit_que_des_codes_et_des_distances(monkeypatch):
    liste = pd.DataFrame(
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
    voisins = pd.DataFrame(
        {
            "iata": ["CDG", "ORY", "<i>", None],
            "lat": [49.0, 48.72, 49.0, 49.0],
            "lon": [2.5, 2.38, 2.5, 2.5],
        }
    )
    monkeypatch.setattr(relief, "aeroports", lambda: liste)
    monkeypatch.setattr(relief, "load", lambda sql, params=(): voisins)
    scene = pd.DataFrame({"x": [0.0], "y": [0.0], "z": [1.0], "p": [1]})
    description, calques = _calques(relief.scene_couloirs("LFPG", scene, "biais", (1180, 560)))
    assert description["views"][0]["orthographic"] is False
    textes = [d["t"] for d in calques["reperes"]["data"]]
    assert textes == ["10 km", "20 km", "40 km", "CDG", "ORY"]
    _, calques = _calques(relief.scene_couloirs("LFPG", scene, "cote", (1180, 560)))
    assert [d["t"] for d in calques["reperes"]["data"]] == ["CDG", "ORY"]


def test_les_requetes_lient_leurs_valeurs():
    for requete in (relief.ETAGES_SQL, relief.COULOIRS_SQL, relief.VOISINS_SQL):
        assert "?" in requete and "{" not in requete
