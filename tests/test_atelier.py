"""L'atelier : 77 avions modélisés d'après leurs cotes, en glTF valides et sûrs à servir."""

from __future__ import annotations

import csv
import json
import struct
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from atelier import avion
from atelier.avion import RENDUS, calculer, ecrire, empreinte, modeler, nom_de_fichier
from atelier.gabarits import REFERENTIEL, _ligne, gabarits
from atelier.maillage import glb

TYPES = Path(__file__).resolve().parents[1] / "dbt" / "emissair" / "seeds" / "types_avions.csv"
#: Un type par famille de formes : biréacteur, quadriréacteur, double pont, bosse,
#: moteurs arrière en T, turbopropulseur à aile haute et à aile basse.
ECHANTILLON = ("A20N", "B38M", "A388", "B744", "A346", "CRJ9", "AT76", "JS41")


def lire_glb(contenu: bytes) -> tuple[dict, bytes]:
    magie, version, total = struct.unpack_from("<4sII", contenu)
    assert (magie, version, total) == (b"glTF", 2, len(contenu))
    taille_json, genre = struct.unpack_from("<I4s", contenu, 12)
    assert genre == b"JSON" and taille_json % 4 == 0
    document = json.loads(contenu[20 : 20 + taille_json])
    debut = 20 + taille_json
    taille_bin, genre = struct.unpack_from("<I4s", contenu, debut)
    assert genre == b"BIN\0" and taille_bin % 4 == 0
    binaire = contenu[debut + 8 : debut + 8 + taille_bin]
    assert len(binaire) == taille_bin == document["buffers"][0]["byteLength"]
    return document, binaire


def tableau(document: dict, binaire: bytes, indice: int) -> np.ndarray:
    accesseur = document["accessors"][indice]
    vue = document["bufferViews"][accesseur["bufferView"]]
    genre = {5126: "<f4", 5123: "<u2", 5125: "<u4"}[accesseur["componentType"]]
    largeur = {"VEC3": 3, "SCALAR": 1}[accesseur["type"]]
    n = accesseur["count"] * largeur
    assert vue["byteOffset"] + n * np.dtype(genre).itemsize <= len(binaire)
    assert vue["byteOffset"] % 4 == 0
    donnees = np.frombuffer(binaire, genre, n, vue["byteOffset"])
    return donnees.reshape(-1, largeur) if largeur > 1 else donnees


def points_du_monde(document: dict, binaire: bytes) -> np.ndarray:
    """Tous les sommets, remis dans le repère de l'atelier (x avant, y gauche, z haut)."""
    paquets = [
        tableau(document, binaire, p["attributes"]["POSITION"])
        for p in document["meshes"][0]["primitives"]
    ]
    gltf = np.vstack(paquets)
    return gltf[:, [2, 0, 1]]


# -- Le référentiel -----------------------------------------------------------------------


def test_le_referentiel_couvre_exactement_les_types_du_modele_carbone():
    with TYPES.open(encoding="utf-8") as f:
        estimes = {ligne["type"] for ligne in csv.DictReader(f)}
    assert set(gabarits()) == estimes
    assert len(gabarits()) == 77


def test_une_cote_absurde_est_refusee():
    with REFERENTIEL.open(encoding="utf-8") as f:
        brut = next(csv.DictReader(f))
    _ligne(brut)
    for champ, valeur in (("longueur_m", "400"), ("aile", "volante"), ("type", "../x")):
        with pytest.raises(ValueError):
            _ligne({**brut, champ: valeur})


# -- Les maquettes ----------------------------------------------------------------------


@pytest.mark.parametrize("code", sorted(gabarits()))
def test_chaque_maquette_a_les_cotes_publiees(code):
    """Longueur et envergure à 1 % près : la maquette est celle du type, pas d'une famille."""
    g = gabarits()[code]
    document, binaire = lire_glb(glb(calculer(code, "maquette").maillage))
    p = points_du_monde(document, binaire)
    assert np.ptp(p[:, 0]) == pytest.approx(g.longueur, rel=0.01)
    assert np.ptp(p[:, 1]) == pytest.approx(g.envergure, rel=0.01)
    # Symétrique : l'aile droite est le miroir de la gauche.
    assert p[:, 1].max() == pytest.approx(-p[:, 1].min(), abs=0.01)


@pytest.mark.parametrize("code", ECHANTILLON)
def test_le_plan_pose_ses_roues_au_sol_et_sa_derive_a_la_hauteur_publiee(code):
    g = gabarits()[code]
    mq = calculer(code, "plan")
    document, binaire = lire_glb(glb(mq.maillage))
    p = points_du_monde(document, binaire)
    assert p[:, 2].min() == pytest.approx(mq.z_sol, abs=0.02)
    assert p[:, 2].max() - mq.z_sol == pytest.approx(g.hauteur, rel=0.02)
    assert p[:, 0].max() == pytest.approx(mq.x_nez, abs=0.05)


@pytest.mark.parametrize("rendu", RENDUS)
@pytest.mark.parametrize("code", ECHANTILLON)
def test_le_fichier_est_un_gltf_valide(code, rendu):
    document, binaire = lire_glb(glb(calculer(code, rendu).maillage))
    assert document["asset"]["version"] == "2.0"
    modes = []
    for primitive in document["meshes"][0]["primitives"]:
        positions = tableau(document, binaire, primitive["attributes"]["POSITION"])
        indices = tableau(document, binaire, primitive["indices"])
        assert np.isfinite(positions).all()
        assert indices.max() < len(positions)
        accesseur = document["accessors"][primitive["attributes"]["POSITION"]]
        assert accesseur["min"] == pytest.approx(positions.min(axis=0).tolist(), abs=1e-3)
        assert accesseur["max"] == pytest.approx(positions.max(axis=0).tolist(), abs=1e-3)
        assert len(indices) % (3 if primitive["mode"] == 4 else 2) == 0
        if "NORMAL" in primitive["attributes"]:
            normales = tableau(document, binaire, primitive["attributes"]["NORMAL"])
            assert np.linalg.norm(normales, axis=1) == pytest.approx(1, abs=1e-3)
        modes.append(primitive["mode"])
    # Le plan : des faces sombres et des traits clairs ; la maquette : des faces éclairées.
    if rendu == "plan":
        assert 1 in modes and "KHR_materials_unlit" in document["extensionsUsed"]
    else:
        assert set(modes) == {4}


def test_les_maquettes_restent_legeres():
    """Le relief en montre des dizaines à la fois : chacune sous 200 Ko."""
    for code in ECHANTILLON:
        assert len(glb(calculer(code, "maquette").maillage)) < 200_000
        assert len(glb(calculer(code, "plan").maillage)) < 1_200_000


def test_les_formes_suivent_le_referentiel():
    """Un 747 a sa bosse, un A380 deux ponts, un ATR ses hélices : des repères le disent."""
    assert "Pont supérieur" in calculer("B744", "plan").reperes
    assert "Double pont" in calculer("A388", "plan").reperes
    assert "Hélice" in calculer("AT76", "plan").reperes
    assert "Réacteur" in calculer("CRJ9", "plan").reperes
    assert "Sharklet" in calculer("A20N", "plan").reperes


@pytest.mark.parametrize("code", ECHANTILLON)
def test_les_reperes_tombent_sur_l_avion(code):
    g = gabarits()[code]
    mq = calculer(code, "plan")
    for nom, (x, y, z) in mq.reperes.items():
        assert mq.x_queue - 0.5 <= x <= mq.x_nez + 0.5, nom
        assert abs(y) <= g.envergure / 2 + 0.5, nom
        assert mq.z_sol - 0.5 <= z <= mq.z_sol + g.hauteur + 0.5, nom


def test_un_gabarit_modifie_change_la_maquette():
    g = gabarits()["A320"]
    court = modeler(replace(g, longueur=30.0), "maquette")
    document, binaire = lire_glb(glb(court.maillage))
    assert np.ptp(points_du_monde(document, binaire)[:, 0]) == pytest.approx(30.0, rel=0.01)


# -- Les fichiers -----------------------------------------------------------------------


def test_le_nom_porte_l_empreinte_et_refuse_ce_qui_n_est_pas_un_type():
    assert nom_de_fichier("A320", "plan") == f"A320-{empreinte()}.glb"
    for code in ("../../etc/passwd", "A320/../x", "a320", "", "ZZZZ", None):
        with pytest.raises(KeyError):
            nom_de_fichier(code, "plan")
    with pytest.raises(KeyError):
        nom_de_fichier("A320", "../plan")


def test_l_ecriture_est_atomique_et_chasse_les_anciennes_versions(tmp_path, monkeypatch):
    chemin = ecrire("AT76", "maquette", tmp_path)
    fichier = tmp_path / chemin
    assert chemin == f"maquette/AT76-{empreinte()}.glb" and fichier.is_file()
    lire_glb(fichier.read_bytes())
    assert not list(tmp_path.rglob("*.tmp"))
    # Déjà écrite : rien ne se recalcule.
    monkeypatch.setattr(avion, "glb", lambda _: pytest.fail("recalculée"))
    assert ecrire("AT76", "maquette", tmp_path) == chemin
    # Une version d'un ancien code disparaît quand la nouvelle s'écrit.
    monkeypatch.undo()
    ancienne = tmp_path / "maquette" / "AT72-0000000000.glb"
    ancienne.write_bytes(b"vieux")
    ecrire("AT72", "maquette", tmp_path)
    assert not ancienne.exists()
    assert (tmp_path / "maquette" / f"AT76-{empreinte()}.glb").exists()
