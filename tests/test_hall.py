"""La barre du site, la page suivante et la palette.

Ce HTML part dans `st.html` : aucune valeur venue des donnees n'y entre, et
chaque lien doit mener a une page que `vues/pages.py` sait dessiner.
"""

from __future__ import annotations

import re

import hall
from vues import pages


def test_chaque_page_annoncee_sait_se_dessiner():
    assert set(pages.RENDUS) == set(hall.PAGES)
    assert set(hall.ANCIENS_ONGLETS.values()) <= set(hall.PAGES)


def test_les_adresses_des_pages_sont_uniques_et_simples():
    chemins = [chemin for nom, (chemin, _, _) in hall.PAGES.items() if nom != hall.ACCUEIL]
    assert len(set(chemins)) == len(chemins)
    assert all(re.fullmatch(r"[a-z]+", chemin) for chemin in chemins)


def test_l_enseigne_mene_a_chaque_page_du_menu_et_marque_celle_a_l_ecran():
    # C'est le seul menu, sur ordinateur comme sur telephone.
    for page in hall.PAGES:
        enseigne = hall.enseigne(page)
        for nom in hall.MENU:
            assert f'data-hall="page" data-cible="{nom}"' in enseigne
        assert enseigne.count('aria-current="page"') == 1
        assert f'data-page="{page}"' in enseigne
        assert 'data-hall="palette"' in enseigne


def test_une_page_hors_du_menu_allume_les_coulisses():
    for page in hall.EN_PIED:
        assert 'data-cible="Coulisses" aria-current="page"' in hall.enseigne(page)


def test_chaque_page_mene_a_une_autre_sauf_l_accueil_et_le_copilote():
    # L'accueil a ses portes ; au copilote, la conversation tient le bas de l'ecran.
    assert set(hall.PAGES) - set(hall.SUITES) == {hall.ACCUEIL, "Copilote IA"}
    for page, (cible, _) in hall.SUITES.items():
        assert cible != page
        assert f'data-cible="{cible}"' in hall.porte_suivante(page)
    assert hall.porte_suivante(hall.ACCUEIL) == ""


def test_chaque_page_a_ses_mots_cles():
    assert set(hall.MOTS_CLES) == set(hall.PAGES)


def test_le_script_n_ecrit_jamais_de_html():
    # Les textes entrent dans la palette comme du texte : textContent seulement.
    assert "innerHTML" not in hall.NAVIGATION_JS
    assert "insertAdjacentHTML" not in hall.NAVIGATION_JS
    assert "__RUBRIQUES__" not in hall.NAVIGATION_JS
    assert "__MOTS__" not in hall.NAVIGATION_JS
