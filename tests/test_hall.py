"""La barre du site, la page suivante et la palette.

Ce HTML part dans `st.html` : aucune valeur venue des donnees n'y entre, et
chaque lien doit mener a une page que `vues/pages.py` sait dessiner.
"""

from __future__ import annotations

import re
from itertools import pairwise
from pathlib import Path

import ciel
import hall
from vues import accueil, composition, pages, rubriques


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


def test_chaque_mot_du_menu_dit_ce_qu_il_contient():
    enseigne = hall.enseigne(hall.ACCUEIL)
    for nom in hall.MENU:
        assert f'data-voir="{hall.PAGES[nom][2]}"' in enseigne


def test_le_sommaire_mene_a_chaque_partie_de_la_page(monkeypatch):
    for nom, sections in {
        "Aujourd'hui": rubriques.AUJOURDHUI,
        "Trafic": rubriques.TRAFIC,
        "Relief": rubriques.RELIEF,
        "Carbone": rubriques.CARBONE,
        "Coulisses": rubriques.COULISSES,
    }.items():
        monkeypatch.setitem(composition.st.session_state, "page_ouverte", nom)
        sommaire = composition.sommaire(sections)
        assert f'class="sommaire p-{hall.PAGES[nom][0]}"' in sommaire
        for i, section in enumerate(sections):
            assert f'data-cible="{i}">{section.court}</a>' in sommaire
    assert composition.sommaire(accueil.SECTIONS) == "", "l'accueil a ses reperes"


def test_chaque_scene_a_son_repere_son_texte_et_son_cadre():
    reperes, textes = accueil._reperes(), accueil._textes([])
    for scene, nom in accueil.SCENES:
        assert f'data-s="{scene}"><span>{nom}</span>' in reperes
        assert f'class="dit" data-s="{scene}"' in textes
        assert re.search(rf"^  {scene}: \(", ciel.JS, re.M), "scene inconnue de voyage.js"
    # On avance d'un bouton, et on quitte la visite de n'importe ou.
    for (scene, _), (suivante, _) in pairwise(accueil.SCENES):
        texte = textes.split(f'data-s="{scene}"')[1].split("</section>")[0]
        assert f'data-cible="{suivante}"' in texte
    assert 'data-cible="libre"' in reperes


def test_la_molette_descend_dans_la_page_sauf_pendant_la_visite():
    """Le globe prenait 32 crans de molette avant le premier mot de la page."""
    css = (Path(accueil.__file__).parents[1] / "client" / "accueil.css").read_text(encoding="utf-8")
    assert "html:not([data-visite]) :is(.etape, .reperes){ display:none; }" in css
    assert "if (!regie.visite) return ['libre', 0];" in ciel.JS
    assert "visite: false," in ciel.JS, "la visite ne se lance que sur demande"


def test_le_globe_s_ouvre_au_visiteur_sans_rien_lui_imposer():
    """L'arrivee de sept secondes masquait les commandes : le radar se demande."""
    assert "radar: false" in ciel.JS and "arrivee" not in ciel.CSS
    assert re.search(r"boutonRadar\.addEventListener\('click', basculerRadar\)", ciel.JS)
    assert ciel.JS.count("memoire.radar = true") == 1, "seul le bouton ouvre le radar"
    # Dans une scene, le globe tire par le visiteur n'est plus repris.
    assert "regie.tenu = regie.actif" in ciel.JS
    assert not re.search(r'data-scene="libre"\]\)\{ pointer-events:none', ciel.CSS)


def test_l_accueil_donne_acces_aux_pages_meme_sans_donnees(monkeypatch):
    def panne():
        raise OSError("entrepot absent")

    for nom in (
        "charger_ecarts",
        "derniere_prevision",
        "charger_indice_carbone",
        "passages_par_jour",
    ):
        monkeypatch.setattr(accueil, nom, panne)
    portes = accueil.portes()
    for nom in hall.MENU:
        if nom != hall.ACCUEIL:
            assert f'data-cible="{nom}"' in portes


def test_une_page_hors_du_menu_allume_les_coulisses():
    for page in hall.EN_PIED:
        assert re.search(r'data-cible="Coulisses" [^>]*aria-current="page"', hall.enseigne(page))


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
