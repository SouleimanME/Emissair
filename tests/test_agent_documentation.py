"""Ce que l'agent peut lire du projet lui-meme."""

from __future__ import annotations

import re

import pytest

from skytrace.agent.documentation import DEPOT, lire
from skytrace.agent.tools import Toolbox
from skytrace.config import PROJECT_ROOT

SECTIONS = lire(PROJECT_ROOT)


def test_les_sujets_d_un_recruteur_ont_leur_section():
    """Renommer un titre ne doit pas faire disparaitre un sujet en silence."""
    noms = " ".join(SECTIONS)
    for sujet in (
        "carbone",
        "no2",
        "24-prochaines-heures",
        "decision/duckdb",
        "decision/dagster",
        "passage-a-l-echelle",
        "securite",
        "qualite-des-donnees",
        "limites-connues",
    ):
        assert sujet in noms, sujet


@pytest.mark.parametrize("nom", SECTIONS)
def test_une_section_se_lit_et_ses_liens_s_ouvrent(nom):
    section = SECTIONS[nom]
    assert 40 < len(section.texte) < 8000, "une section trop longue coute a chaque question"
    for cible in re.findall(r"\]\(([^)\s]+)\)", section.texte):
        assert cible.startswith("http"), cible
        if cible.startswith(DEPOT):
            assert (PROJECT_ROOT / cible.removeprefix(DEPOT).split("#")[0]).exists(), cible


def test_les_modes_d_emploi_du_proprietaire_ne_sont_pas_proposes():
    fichiers = {section.fichier for section in SECTIONS.values()}
    assert not fichiers & {"docs/mise-en-service.md", "docs/r2.md", "docs/surveillance-externe.md"}


def test_l_outil_ne_lit_que_les_sections_connues(mini_warehouse):
    boite = Toolbox(*mini_warehouse)
    nom = next(n for n in SECTIONS if "carbone" in n)
    assert "EMEP" in boite.execute("read_documentation", {"section": nom}).content
    for piege in ("../.env", ".env", "docs/r2.md", ""):
        assert boite.execute("read_documentation", {"section": piege}).is_error


def test_sans_docs_l_outil_n_est_pas_propose(mini_warehouse, tmp_path):
    boite = Toolbox(*mini_warehouse, racine=tmp_path)
    assert "read_documentation" not in {o["name"] for o in boite.definitions()}
