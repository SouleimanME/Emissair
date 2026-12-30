"""Le hangar et son plan coté : la caméra, les cotes, les légendes, le bilan carbone."""

from __future__ import annotations

import json
import math
from dataclasses import replace

import duckdb
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("pydeck")
pytest.importorskip("streamlit")

from atelier.avion import calculer
from atelier.gabarits import gabarits
from vues import hangar, modeles, plan
from vues.plan import ANGLES, Camera


def _bilan() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "type": ["A20N", "A320", "AT76", "B77W"],
            "vols": [400, 100, 50, 30],
            "co2_tonnes": [1000.0, 300.0, 40.0, 900.0],
            "sieges_km": [1.6e7, 4.0e6, 6.0e5, 1.1e7],
            "g_co2_siege_km": [62.5, 75.0, 66.7, 81.8],
            "distance_moyenne_km": [1200.0, 900.0, 350.0, 7000.0],
            "co2_siege_kg": [80.0, 70.0, 25.0, 560.0],
            "debut": pd.to_datetime(["2026-12-01"] * 4),
            "fin": pd.to_datetime(["2026-12-28"] * 4),
        }
    )


def _calques(carte) -> dict[str, dict]:
    return {c["id"]: c for c in json.loads(carte.to_json())["layers"]}


# -- La requête -----------------------------------------------------------------------


def test_la_requete_est_fixe_et_agrege_les_vols_complets():
    sql = hangar.SQL_PAR_TYPE
    assert "marts.fct_vols_co2" in sql and "group by aircraft_type" in sql
    # Aucune valeur n'y entre : ni paramètre, ni gabarit de chaîne.
    assert "?" not in sql and "{" not in sql and "%" not in sql


def test_sans_la_table_le_bilan_est_vide(monkeypatch):
    def absente(sql, params=()):
        raise duckdb.CatalogException("Table with name fct_vols_co2 does not exist")

    monkeypatch.setattr(hangar, "load", absente)
    assert hangar.emissions_par_type().empty
    assert hangar.type_par_defaut(pd.DataFrame()) == "A20N"


def test_le_type_par_defaut_est_le_plus_observe():
    assert hangar.type_par_defaut(_bilan()) == "A20N"
    inconnu = pd.DataFrame({"type": ["ZZZZ", "AT76"], "vols": [9999, 3]})
    assert hangar.type_par_defaut(inconnu) == "AT76"


def test_les_types_sont_ranges_par_categorie():
    codes = hangar.types_du_hangar()
    assert sorted(codes) == sorted(gabarits())
    categories = [hangar.categories()[c] for c in codes]
    assert categories == sorted(categories, key=list(hangar.CATEGORIES_CARBONE).index)


# -- La géométrie de l'écran --------------------------------------------------------------


@pytest.mark.parametrize("angle", list(ANGLES))
def test_la_camera_a_deux_axes_orthonormes(angle):
    _, elevation, azimut = ANGLES[angle]
    cam = Camera(elevation, azimut)
    assert np.linalg.norm(cam.droite) == pytest.approx(1)
    assert np.linalg.norm(cam.haut) == pytest.approx(1)
    assert cam.droite @ cam.haut == pytest.approx(0, abs=1e-9)
    assert cam.ecran(cam.deplacer([1, 2, 3], 4, -5)) == pytest.approx(
        np.add(cam.ecran([1, 2, 3]), [4, -5]), abs=2e-3
    )


def test_de_cote_le_nez_est_a_droite_et_de_face_l_aile_droite_a_gauche():
    cote = Camera(*ANGLES["cote"][1:])
    assert cote.ecran([1, 0, 0])[0] > 0 and cote.ecran([0, 0, 1])[1] > 0
    face = Camera(*ANGLES["face"][1:])
    # De face, l'aile droite de l'avion (y < 0) est à la gauche de qui le regarde.
    assert face.ecran([0, -1, 0])[0] < 0


def test_les_legendes_s_etalent_sans_se_chevaucher():
    hauteurs = [10.0, 9.9, 9.8, 2.0, 1.9]
    etalees = plan.etaler(hauteurs, 1.0)
    assert all(a - b >= 1.0 - 1e-9 for a, b in zip(etalees, etalees[1:], strict=False))
    # Un groupe reste centré sur ses repères ; un repère isolé ne bouge pas.
    assert sum(etalees[:3]) / 3 == pytest.approx(9.9)
    assert plan.etaler([5.0], 1.0) == [5.0]


# -- La scène ---------------------------------------------------------------------------


@pytest.mark.parametrize("angle", list(ANGLES))
def test_la_scene_cote_et_legende_l_avion(angle):
    carte = plan.scene_plan("A20N", angle, (1180, 600), legender=True)
    calques = _calques(carte)
    maquette = calques["plan_A20N"]
    # Une chaîne nue serait lue comme une expression : la maquette ne se chargerait jamais.
    assert maquette["scenegraph"].startswith("app/static/modeles/plan/A20N-")
    assert maquette["getOrientation"] == [0, 90, 90]
    # Vus de côté, des traits couchés au sol disparaîtraient.
    assert calques["cotes"]["billboard"] is True and calques["rappels"]["billboard"] is True
    chiffres = [d["t"] for d in calques["chiffres_cotes"]["data"]]
    assert "37,57\u00a0m" in chiffres or "35,80\u00a0m" in chiffres
    noms = [d["t"] for c in ("noms_start", "noms_end") for d in calques[c]["data"]]
    assert sorted(noms) == sorted(calculer("A20N", "plan").reperes)
    etat = json.loads(carte.to_json())["initialViewState"]
    assert all(math.isfinite(v) for v in etat["target"]) and math.isfinite(etat["zoom"])


def test_les_colonnes_de_legendes_restent_hors_de_l_avion():
    g, mq = gabarits()["B744"], calculer("B744", "plan")
    cam = Camera(*ANGLES["cote"][1:])
    coins = plan.boite(g, mq)
    sens_de = plan.cotes_des_legendes(mq.reperes, cam)
    cadre = plan.cadrer(coins, cam, (1180, 600), (200, 200))
    _, _, noms = plan.legendes(mq.reperes, cam, cadre, sens_de)
    xs = [cam.ecran(c)[0] for c in coins]
    for nom in noms:
        x = cam.ecran(nom["pos"])[0]
        assert x > max(xs) if nom["ancre"] == "start" else x < min(xs)
    # Les deux colonnes se partagent les repères, à un près.
    assert abs(sum(sens_de.values())) <= 1


def test_sur_telephone_ni_legendes_ni_marges():
    calques = _calques(plan.scene_plan("AT76", "face", (350, 300), legender=False))
    assert "rappels" not in calques and "cotes" in calques


def test_le_cartouche_echappe_ce_qu_il_ecrit():
    g = replace(gabarits()["A320"], nom="<img src=x onerror=alert(1)>")
    html = hangar.cartouche(g, "A320", "monocouloir")
    assert "<img" not in html and "&lt;img" in html
    assert "Monocouloir" in html and "170 en configuration type" in html


def test_la_motorisation_se_dit_en_francais():
    assert hangar.moteurs(gabarits()["A388"]).startswith("Quatre réacteurs sous l'aile")
    assert hangar.moteurs(gabarits()["CRJ9"]).startswith("Deux réacteurs à l'arrière")
    assert hangar.moteurs(gabarits()["AT76"]).startswith("Deux turbopropulseurs")


# -- Le bilan -----------------------------------------------------------------------------


def test_le_rapport_compare_a_la_moyenne_ponderee_de_la_categorie():
    rapports = hangar.rapports(_bilan(), hangar.categories())
    # Monocouloirs : 1 300 t sur 2,0e7 sièges-km, soit 65 g en moyenne.
    assert rapports["A20N"] == pytest.approx(62.5 / 65)
    assert rapports["A320"] == pytest.approx(75 / 65)
    assert rapports["AT76"] == pytest.approx(1.0, rel=1e-3)


def test_le_titre_et_le_chapeau():
    ligne = _bilan().iloc[0]
    assert hangar.titre(gabarits()["A20N"], ligne).startswith("Airbus A320neo : 62\u00a0g")
    chapeau = hangar.chapeau(ligne, 62.5 / 65, "monocouloir")
    assert "400 vols complets" in chapeau and "4\u00a0% de moins" in chapeau
    assert ".." not in chapeau
    assert "Aucun vol" in hangar.chapeau(None, None, None)


def test_le_classement_met_le_type_choisi_en_avant():
    html = hangar.classement_de_categorie("A320", _bilan(), hangar.categories())
    assert html.index("Airbus A320neo") < html.index(">Airbus A320<")
    assert html.count("class=bleu") == 1 and "class=gris" in html


def test_les_teintes_vont_du_sobre_au_gourmand():
    assert hangar.teinte(0.7) == list(hangar.rgb(hangar.SOBRE))
    assert hangar.teinte(1.0) == list(hangar.rgb(hangar.MOYEN))
    assert hangar.teinte(1.4) == list(hangar.rgb(hangar.GOURMAND))
    assert hangar.teinte(None) == list(hangar.rgb(hangar.INCONNU))


def test_la_flotte_range_chaque_type_une_fois_sans_chevauchement():
    places = hangar.rangement(list(gabarits()), _bilan(), hangar.categories())
    assert sorted(p["code"] for p in places) == sorted(gabarits())
    rangees: dict[float, list] = {}
    for p in places:
        rangees.setdefault(p["y"], []).append(p)
    for rangee in rangees.values():
        rangee.sort(key=lambda p: p["x"])
        for a, b in zip(rangee, rangee[1:], strict=False):
            demi = (gabarits()[a["code"]].envergure + gabarits()[b["code"]].envergure) / 2
            assert b["x"] - a["x"] >= demi
    # Les monocouloirs observés passent du plus sobre au moins sobre.
    mono = [p["code"] for p in places if p["code"] in ("A20N", "A320")]
    assert mono == ["A20N", "A320"]


def test_la_flotte_se_dessine_avec_une_infobulle_a_gabarit_fixe():
    carte = hangar.scene_flotte(_bilan(), hangar.categories(), (1180, 600))
    calques = _calques(carte)
    assert sum(c["@@type"] == "ScenegraphLayer" for c in calques.values()) == 77
    a20n = calques["flotte_A20N"]
    assert a20n["data"][0]["d"] == "62 g de CO₂ par siège-km"
    assert a20n["scenegraph"].startswith("app/static/modeles/maquette/A20N-")
    # Un gabarit fixe : les valeurs n'y entrent que comme texte.
    assert carte._tooltip["html"] == "<b>{nom}</b><br/>{d}"


# -- Les fichiers des maquettes -------------------------------------------------------------


def test_les_maquettes_s_ecrivent_hors_du_depot(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYTRACE_MODELES_DIR", str(tmp_path))
    adresse = modeles.url("E190", "maquette")
    assert adresse.startswith("app/static/modeles/maquette/E190-")
    assert (tmp_path / adresse.removeprefix("app/static/modeles/")).is_file()
    assert modeles.prete("E190")


def test_un_dossier_en_lecture_seule_envoie_la_maquette_dans_la_page(monkeypatch):
    def refuse(*_):
        raise PermissionError("lecture seule")

    monkeypatch.setattr(modeles, "ecrire", refuse)
    assert modeles.url("AT76", "maquette").startswith("data:model/gltf-binary;base64,")


def test_le_fil_construit_toutes_les_maquettes(tmp_path, monkeypatch):
    deux = {c: gabarits()[c] for c in ("AT76", "E190")}
    monkeypatch.setattr(modeles, "gabarits", lambda: deux)
    modeles._tout_construire("maquette", tmp_path)
    assert sorted(f.name.split("-")[0] for f in (tmp_path / "maquette").iterdir()) == [
        "AT76",
        "E190",
    ]


def test_le_relief_prend_le_representant_tant_que_la_maquette_manque(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYTRACE_MODELES_DIR", str(tmp_path))
    assert modeles.modele_du_relief("AT72", "turbopropulseur") == "AT76"
    assert modeles.modele_du_relief("ZZZZ", None) == "A320"
    assert modeles.modele_du_relief(float("nan"), float("nan")) == "A320"
    modeles.url("AT72", "maquette")
    assert modeles.modele_du_relief("AT72", "turbopropulseur") == "AT72"
