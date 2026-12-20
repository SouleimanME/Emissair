"""Le hall de departs : tableau des rubriques et bandeau.

Ce HTML part dans `st.markdown(unsafe_allow_html=True)` : seuls les noms de
compagnies viennent de l'exterieur, et ils doivent arriver echappes.
"""

from __future__ import annotations

import hall


def test_apercus_echappe_les_noms_de_compagnies():
    textes = hall.apercus(10, 20, "<img src=x onerror=alert(1)>", "A & B")
    assert "<img" not in textes["Carbone"]
    assert "&lt;img src=x onerror=alert(1)&gt;" in textes["Carbone"]
    assert "A &amp; B" in textes["Carbone"]


def test_apercus_sans_indice_carbone_reste_lisible():
    textes = hall.apercus(10, 20)
    assert "siège-kilomètre" in textes["Carbone"]
    assert set(textes) == set(hall.ONGLETS) | set(hall.PAGES)


def test_tableau_liste_chaque_rubrique_avec_son_action():
    tableau = hall.tableau_departs(hall.apercus(1, 2))
    for nom in hall.ONGLETS:
        assert f'data-hall="onglet" data-cible="{nom}"' in tableau
    for nom, chemin in hall.PAGES.items():
        assert f'href="{chemin}" data-hall="page" data-cible="{nom}"' in tableau
    assert tableau.count('class="depart"') == len(hall.ONGLETS) + len(hall.PAGES)


def test_l_enseigne_mene_a_toutes_les_pages_et_marque_celle_a_l_ecran():
    # Sur telephone, c'est le seul menu : Streamlit y replie le sien dans une
    # barre laterale que le site masque.
    assert set(hall.MENU) == {"Radar"} | set(hall.PAGES)
    for page in hall.MENU:
        enseigne = hall.enseigne(page)
        for nom in hall.MENU:
            assert f'data-hall="page" data-cible="{nom}"' in enseigne
        assert enseigne.count('aria-current="page"') == 1
        assert f'data-cible="{page}" aria-current="page"' in enseigne
        assert 'data-hall="palette"' in enseigne


def test_bandeau_cache_par_defaut_et_complet():
    bandeau = hall.bandeau()
    assert 'aria-hidden="true"' in bandeau
    assert bandeau.count('data-hall="onglet"') == len(hall.ONGLETS)
    assert bandeau.count('data-hall="page"') == len(hall.PAGES)


def test_la_palette_s_ouvre_depuis_le_tableau_et_le_bandeau():
    assert 'data-hall="palette"' in hall.tableau_departs(hall.apercus(1, 2))
    assert 'data-hall="palette"' in hall.bandeau()


def test_chaque_rubrique_a_ses_mots_cles():
    assert set(hall.MOTS_CLES) == set(hall.ONGLETS) | set(hall.PAGES)


def test_le_script_n_ecrit_jamais_de_html():
    # Les apercus entrent dans la palette comme du texte : textContent seulement.
    assert "innerHTML" not in hall.NAVIGATION_JS
    assert "insertAdjacentHTML" not in hall.NAVIGATION_JS
    assert "__RUBRIQUES__" not in hall.NAVIGATION_JS
    assert "__MOTS__" not in hall.NAVIGATION_JS
