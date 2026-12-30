"""Les maquettes d'avions : des glTF valides, aux proportions réelles, à jour."""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import modeler_avions as m


def _lire(contenu: bytes) -> tuple[dict, bytes]:
    magie, version, total = struct.unpack_from("<4sII", contenu)
    assert (magie, version, total) == (b"glTF", 2, len(contenu))
    taille_json, genre = struct.unpack_from("<I4s", contenu, 12)
    assert genre == b"JSON"
    document = json.loads(contenu[20 : 20 + taille_json])
    debut = 20 + taille_json
    taille_bin, genre = struct.unpack_from("<I4s", contenu, debut)
    assert genre == b"BIN\0"
    return document, contenu[debut + 8 : debut + 8 + taille_bin]


def _positions(document: dict, binaire: bytes) -> list[tuple[float, float, float]]:
    points = []
    for primitive in document["meshes"][0]["primitives"]:
        accesseur = document["accessors"][primitive["attributes"]["POSITION"]]
        vue = document["bufferViews"][accesseur["bufferView"]]
        for i in range(accesseur["count"]):
            points.append(struct.unpack_from("<3f", binaire, vue["byteOffset"] + 12 * i))
    return points


@pytest.mark.parametrize("nom", list(m.GABARITS))
def test_chaque_maquette_versionnee_est_celle_que_produit_le_script(nom):
    """Modifier le script sans régénérer laisserait en ligne l'ancienne silhouette."""
    versionnee = (m.DOSSIER / f"{nom}.glb").read_bytes()
    document, binaire = _lire(versionnee)
    attendu, binaire_attendu = _lire(m.glb(m.modeler(m.GABARITS[nom])))
    assert document == attendu
    # Les flottants peuvent différer au dernier bit d'une plateforme à l'autre.
    for a, b in zip(
        _positions(document, binaire), _positions(attendu, binaire_attendu), strict=True
    ):
        assert a == pytest.approx(b, abs=1e-3)


@pytest.mark.parametrize(
    ("nom", "longueur", "envergure"),
    [
        ("monocouloir", 37.6, 35.8),
        ("gros_porteur", 66.8, 64.2),
        ("jet_regional", 36.2, 25.4),
        ("turbopropulseur", 27.2, 27.0),
    ],
)
def test_les_maquettes_ont_les_cotes_des_vrais_avions(nom, longueur, envergure):
    document, binaire = _lire(m.glb(m.modeler(m.GABARITS[nom])))
    points = _positions(document, binaire)
    # Convention glTF : X vers la gauche (envergure), Z vers l'avant (longueur).
    etendue = [max(p[i] for p in points) - min(p[i] for p in points) for i in range(3)]
    assert etendue[2] == pytest.approx(longueur, rel=0.03)
    assert etendue[0] == pytest.approx(envergure, rel=0.05)
    # L'origine est au centre de gravité, le nez 45 % de la longueur devant elle.
    assert max(p[2] for p in points) == pytest.approx(0.45 * longueur, rel=0.02)


def test_les_indices_restent_dans_les_sommets():
    for gabarit in m.GABARITS.values():
        maillage = m.modeler(gabarit)
        for positions, normales, indices in maillage.parts.values():
            assert len(positions) == len(normales)
            assert len(indices) % 3 == 0
            assert not indices or max(indices) < len(positions)
            for n in normales:
                assert sum(c * c for c in n) == pytest.approx(1, abs=1e-3)
