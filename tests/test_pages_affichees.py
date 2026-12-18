"""Chaque onglet et chaque page s'affichent sur un vrai entrepot.

Les autres tests du tableau de bord remplacent les vues par des doublures ou
lisent un entrepot de quelques lignes. Aucun ne dessinait les vraies pages sur
un entrepot construit par dbt : un onglet casse par un modele renomme ou une
colonne retiree serait arrive en ligne sans qu'un test rougisse.

Ce test ouvre l'application entiere, onglet par onglet, puis les trois autres
pages, et refuse toute exception - y compris celles que `socle.cadre.section`
confine dans un avertissement « Section ... indisponible » pour que le reste
de la page survive. Une erreur affichee volontairement par une vue
(`st.error`, par exemple une collecte regionale) n'en est pas une.

Il lui faut un entrepot construit : la CI le lance juste apres `dbt build` sur
le jeu synthetique, avec `SKYTRACE_PAGES_SUR_ENTREPOT=1`. Ailleurs, il est
ignore, pour ne jamais telecharger ni reconstruire d'entrepot depuis la suite.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

import hall

DEPOT = Path(__file__).resolve().parents[1]
DELAI = 180

pytestmark = pytest.mark.skipif(
    os.environ.get("SKYTRACE_PAGES_SUR_ENTREPOT") != "1"
    or not Path(os.environ.get("SKYTRACE_DUCKDB_PATH", "")).is_file(),
    reason="demande un entrepot construit (SKYTRACE_PAGES_SUR_ENTREPOT=1, voir la CI)",
)


def _sans_exception(page: AppTest) -> None:
    assert not page.exception, [e.value for e in page.exception]
    confinees = [a.value for a in page.warning if "indisponible :" in a.value]
    assert not confinees, confinees


@pytest.mark.parametrize("onglet", hall.ONGLETS)
def test_chaque_onglet_s_affiche(onglet):
    page = AppTest.from_file(str(DEPOT / "dashboard" / "app.py"), default_timeout=DELAI)
    page.session_state["onglet_ouvert"] = onglet
    page.run()
    _sans_exception(page)
    # L'onglet demande est bien celui qui a ete dessine.
    assert page.session_state["onglet_ouvert"] == onglet


def _une_page(nom: str) -> None:
    from socle import entrepot, theme

    theme.poser_le_theme()
    entrepot.attendre_des_donnees()
    from vues import pages

    getattr(pages, nom)()


@pytest.mark.parametrize("nom", ["page_copilote", "page_donnees", "page_architecture"])
def test_chaque_page_s_affiche(nom, monkeypatch):
    # Le copilote reste en demonstration : aucun appel a Claude depuis la CI.
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    page = AppTest.from_function(_une_page, args=(nom,), default_timeout=DELAI).run()
    _sans_exception(page)
    assert page.markdown, "page vide"
