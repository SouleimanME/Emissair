"""Une exception d'audit ne couvre qu'une faille, et tombe avec son correctif."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from auditer_dependances import EXCEPTIONS, examiner

EXCEPTION = {"GHSA-aaaa": ("pillow", "jamais appele")}


def _rapport(paquet="pillow", ident="CVE-1", alias=("GHSA-aaaa",), correctifs=()):
    faille = {"id": ident, "aliases": list(alias), "fix_versions": list(correctifs)}
    return {"dependencies": [{"name": paquet, "version": "1.0", "vulns": [faille, faille]}]}


def test_une_faille_sans_correctif_couverte_est_toleree():
    verdict = examiner(_rapport(), EXCEPTION)
    assert not verdict.problemes and not verdict.obsoletes
    assert verdict.tolerees == ["pillow 1.0 : CVE-1, toleree : jamais appele"]


def test_l_exception_tombe_des_qu_un_correctif_parait():
    verdict = examiner(_rapport(correctifs=["1.1"]), EXCEPTION)
    assert len(verdict.problemes) == 1 and "1.1" in verdict.problemes[0]
    assert not verdict.tolerees


def test_une_autre_faille_echoue():
    verdict = examiner(_rapport(alias=("GHSA-bbbb",)), EXCEPTION)
    assert verdict.problemes == ["pillow 1.0 : CVE-1, sans correctif"]
    assert verdict.obsoletes == ["GHSA-aaaa"]


def test_l_exception_ne_vaut_que_pour_son_paquet():
    verdict = examiner(_rapport(paquet="requests"), EXCEPTION)
    assert len(verdict.problemes) == 1


def test_un_rapport_sans_faille_passe():
    verdict = examiner({"dependencies": [{"name": "duckdb", "version": "1", "vulns": []}]}, {})
    assert verdict.problemes == verdict.tolerees == verdict.obsoletes == []


def test_chaque_exception_donne_son_paquet_et_son_motif():
    for paquet, motif in EXCEPTIONS.values():
        assert paquet == paquet.lower() and len(motif) > 30
