"""Le ciel en relief : la géométrie, les règles lues dans les données, les scènes."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime

import pandas as pd
import pytest

pytest.importorskip("pydeck")
pytest.importorskip("streamlit")

from vues import modeles, relief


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
    # La semaine en fond, pâle.
    assert calques["PointCloudLayer"]["getColor"] == (f"@@=s ? {[*impair, 55]} : {[*pair, 55]}")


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


def test_les_categories_viennent_du_referentiel_dbt():
    categories = relief.categories()
    assert categories["A320"] == "monocouloir"
    assert categories["AT72"] == "turbopropulseur"
    assert categories["A359"] == "gros_porteur"
    assert set(categories.values()) == set(modeles.REPRESENTANTS)


def _brut(**autres) -> pd.DataFrame:
    ligne = {
        "icao": "39856a",
        "callsign": "AFR123",
        "lon": 2.6,
        "lat": 49.0,
        "alt": 1000.0,
        "cap": 270.0,
        "vz": -4.0,
        "vitesse": 280.0,
        "phase": "descente",
        "type": "A320",
        "modele": "A320-214",
    }
    return pd.DataFrame([ligne | autres])


def test_preparer_echappe_l_infobulle_et_choisit_la_maquette():
    avions = pd.concat(
        [
            _brut(),
            _brut(icao="abc123", callsign="<script>", modele="<img src=x>", type="ZZZZ"),
            _brut(icao="def456", type="AT72", vz=float("nan"), phase="croisiere"),
        ],
        ignore_index=True,
    )
    pret = relief.preparer(avions, 2.5, 49.0)
    # Tant que leurs maquettes manquent, chacun prend celle de sa catégorie.
    assert pret["m"].tolist() == ["A320", "A320", "AT76"]
    assert pret["p"].tolist() == [1, 1, 2]
    # -4 m/s à 280 km/h : une descente d'environ 3°.
    assert pret["pente"][0] == pytest.approx(-2.9, abs=0.1)
    assert pret["pente"][2] == 0
    assert pret["vol"][0] == "AFR123" and pret["detail"][0] == "A320-214"
    assert pret["mesures"][0] == "1\u00a0000 m, 280 km/h, en descente"
    # Un indicatif douteux cède la place à l'adresse OACI ; le modèle perd son HTML.
    assert pret["vol"][1] == "ABC123" and pret["detail"][1] == "img src=x"
    # Sans modèle connu, la catégorie.
    assert pret["detail"][2] == "A320-214"


def test_sans_modele_l_infobulle_dit_la_categorie():
    pret = relief.preparer(_brut(modele=None, type="AT72"), 2.5, 49.0)
    assert pret["detail"][0] == "Turbopropulseur"
    pret = relief.preparer(_brut(modele=None, type=None), 2.5, 49.0)
    assert pret["detail"][0] == "Type inconnu" and pret["m"][0] == "A320"


def test_une_maquette_prete_remplace_celle_de_la_categorie(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYTRACE_MODELES_DIR", str(tmp_path))
    modeles.url("AT72", "maquette")
    assert relief.preparer(_brut(type="AT72"), 2.5, 49.0)["m"].tolist() == ["AT72"]


def test_maintenant_prefere_le_direct(monkeypatch):
    from emissair import live

    positions = pd.DataFrame(
        {
            "aircraft_icao24": ["39856a", "aaaaaa"],
            "callsign": ["AFR123", "LOIN"],
            "latitude": [49.0, 10.0],
            "longitude": [2.6, 10.0],
            "barometric_altitude_ft": [3280.84, 30000],
            "heading_deg": [270.0, 90.0],
            "vertical_rate_ms": [-4.0, 0.0],
            "ground_speed_kt": [150.0, 450.0],
            "flight_phase": ["descente", "croisiere"],
        }
    )
    lu = datetime(2026, 12, 30, 14, 5, tzinfo=UTC)
    monkeypatch.setattr(relief.radar, "lire_le_direct", lambda attente: live.Direct(positions, lu))
    vus = []

    def charger(sql, params=()):
        vus.append(sql)
        return pd.DataFrame({"icao": ["39856a"], "type": ["A320"], "modele": ["A320-214"]})

    monkeypatch.setattr(relief, "load", charger)
    avions, quand = relief.maintenant(48.5, 49.5, 2.0, 3.0)
    assert avions["icao"].tolist() == ["39856a"]
    assert avions["alt"][0] == pytest.approx(1000, abs=0.1)
    assert avions["type"][0] == "A320"
    assert quand == "en direct, à 14\u00a0h\u00a005\u00a0UTC"
    assert vus == [relief.APPAREILS_SQL]


def test_sans_direct_le_releve_le_plus_charge(monkeypatch):
    monkeypatch.setattr(relief.radar, "lire_le_direct", lambda attente: None)
    instant = pd.Timestamp("2026-12-30 18:40", tz="UTC")
    vus = []

    def charger(sql, params=()):
        vus.append((sql, params))
        if sql == relief.POINTE_SQL:
            return pd.DataFrame({"instant": [instant]})
        return _brut().assign(instant=instant)

    monkeypatch.setattr(relief, "load", charger)
    avions, quand = relief.maintenant(48.5, 49.5, 2.0, 3.0)
    assert len(avions) == 1 and "instant" not in avions
    assert quand.startswith("au relevé de 18\u00a0h\u00a040\u00a0UTC")
    assert vus[1] == (relief.MAINTENANT_SQL, (48.5, 49.5, 2.0, 3.0, instant, instant))


def test_les_maquettes_sont_des_adresses_litterales_orientees_par_avion(monkeypatch):
    monkeypatch.setattr(relief.modeles, "chauffer", lambda: None)
    pret = relief.preparer(_brut(), 2.5, 49.0).assign(z=1.0)
    calque = json.loads(relief.Carte(layers=relief.maquettes(pret, 2.0, "[255, 0, 0]")).to_json())[
        "layers"
    ][0]
    assert calque["@@type"] == "ScenegraphLayer"
    # Une chaîne nue serait lue comme une expression : la maquette ne se chargerait jamais.
    assert calque["scenegraph"].startswith("app/static/modeles/maquette/A320-")
    assert "m" not in calque["data"][0]
    assert calque["_lighting"] == "pbr"
    assert calque["getOrientation"] == "@@=[0, 180 - cap, 90 - pente]"
    assert calque["sizeScale"] == pytest.approx(2.0 / relief.LONGUEUR_REFERENCE_M)
    assert calque["pickable"] is True


def test_les_requetes_lient_leurs_valeurs():
    requetes = (relief.ETAGES_SQL, relief.POINTE_SQL, relief.MAINTENANT_SQL, relief.APPAREILS_SQL)
    for requete in requetes:
        assert "?" in requete and "{" not in requete
