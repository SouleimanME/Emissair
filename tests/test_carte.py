"""Cadrage de la carte du radar et rythme de l'onglet Trafic."""

from __future__ import annotations

import inspect

import pytest

from vues import fond, prevision, trafic
from vues.fond import longitude_cadree


def _bords(centre: float, zoom: float, largeur: float) -> tuple[float, float]:
    demi = (largeur / 2) / (512 * 2**zoom) * 360
    return centre - demi, centre + demi


@pytest.mark.parametrize("mediane", [-100.0, -60.0, -28.0, 0.0, 40.0, 120.0, 179.0])
def test_le_planisphere_couvre_toute_la_largeur(mediane):
    """Aucun bord de la carte ne dépasse l'antiméridien : pas de pan vide."""
    largeur = fond.CARTE_LARGEUR_MAX_PX
    centre = longitude_cadree(mediane, fond.CARTE_ZOOM_MIN)
    ouest, est = _bords(centre, fond.CARTE_ZOOM_MIN, largeur)
    assert ouest >= -180 - 1e-9
    assert est <= 180 + 1e-9


def test_le_monde_couvre_la_carte_au_zoom_minimal():
    """Plus petit que la carte, le planisphère laisserait un vide à chaque bord."""
    assert 512 * 2**fond.CARTE_ZOOM_MIN >= fond.CARTE_LARGEUR_MAX_PX


def test_un_centre_deja_valable_est_garde():
    assert longitude_cadree(-3.0, fond.CARTE_ZOOM_MIN) == -3.0
    assert longitude_cadree(2.35, 5.0) == 2.35


def test_monde_plus_etroit_que_la_carte():
    """Au zoom du téléphone, le globe entier tient : centré sur 0."""
    assert longitude_cadree(-90.0, -0.6, largeur_px=343) == 0.0


def test_la_molette_fait_defiler_sans_zoomer():
    """Le script arrête l'évènement avant deck.gl, sans bloquer le défilement."""
    js = fond.MOLETTE_JS
    assert "stopPropagation" in js
    assert "preventDefault" not in js
    assert "ctrlKey" in js
    assert "capture: true" in js


def test_aucune_section_ne_pose_de_separateur():
    """L'espace entre les sections vient de la feuille de style.

    Un trait ajoute par une section laissait une bande vide entre deux blocs.
    """
    for module in (prevision, trafic):
        assert "st.divider()" not in inspect.getsource(module), module.__name__
