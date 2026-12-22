"""Les liens partageables : une adresse est ecrite par n'importe qui."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import ciel
import hall
import liens
import pays
from vues import pages

RACINE = Path(__file__).resolve().parents[1]


def test_les_parametres_connus_sont_lus():
    lu = liens.lire(
        {"avion": " 3944ED ", "cherche": "Air France", "onglet": "carbone", "utm_source": "cv"}
    )
    assert lu == {"avion": "3944ed", "cherche": "Air France", "onglet": "carbone"}


@pytest.mark.parametrize(
    "parametres",
    [
        {"avion": "3944ed' or 1=1 --"},
        {"avion": "zzzzzz"},
        {"cherche": "<script>alert(1)</script>"},
        {"cherche": "a" * 61},
        {"pays": "France\nX"},
        {"compagnie": "   "},
        {"phase": 'x" onload="y'},
        {},
    ],
)
def test_une_valeur_mal_formee_est_ignoree(parametres):
    assert liens.lire(parametres) == {}


def test_c_est_la_valeur_de_la_page_qui_est_rendue():
    """Jamais celle du lien : un filtre inconnu ne s'affiche donc pas."""
    assert liens.retrouver("allemagne", ["France", "Germany"], pays.en_francais) == "Germany"
    assert liens.retrouver("GERMANY", ["France", "Germany"], pays.en_francais) == "Germany"
    assert liens.retrouver("airfrance", ["KLM", "Air France"]) == "Air France"
    assert liens.retrouver("Site pirate", ["France"]) is None
    assert liens.retrouver(None, ["France"]) is None
    assert liens.retrouver("", ["France"]) is None


def test_une_ancienne_adresse_ouvre_la_page_qui_a_remplace_l_onglet():
    for onglet, page in hall.ANCIENS_ONGLETS.items():
        assert pages.page_du_lien({"onglet": onglet.lower()}) == page
    assert pages.page_du_lien({"onglet": "../../etc"}) is None


def test_un_lien_de_filtres_ouvre_la_page_de_la_carte():
    assert pages.page_du_lien({"compagnie": "Air France"}) == "Trafic"
    assert pages.page_du_lien({"avion": "3944ed"}) is None, "l'avion se suit sur le globe"
    assert pages.page_du_lien({}) is None


def test_ce_que_l_adresse_ecrit_se_relit():
    libelles = {"origin_country": pays.en_francais}
    ecrit = liens.decrire({"origin_country": "Germany", "airline_name": "Air France"}, libelles)
    assert ecrit == {"compagnie": "Air France", "pays": "Allemagne"}
    assert liens.lire(ecrit) == ecrit


def test_le_navigateur_remplace_l_adresse_sans_l_empiler():
    """`pushState` ajouterait une etape au bouton Precedent a chaque clic."""
    assert "replaceState" in liens.JS and "pushState" not in liens.JS
    assert "innerHTML" not in liens.JS and "__" not in liens.JS
    assert re.search(r'const CLES = \["avion", "cherche", "onglet"', liens.JS)


def test_le_globe_annonce_et_relit_l_avion_et_la_recherche():
    assert "emissair:lien" in ciel.JS and "emissair:lien" in liens.JS
    assert "ids.includes(lien.avion)" in ciel.JS
