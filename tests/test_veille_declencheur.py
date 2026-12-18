"""La veille voit-elle le declencheur externe se taire ?

Le cron tiers lance l'essentiel des collectes horaires avec un jeton qui
expire. Ce controle se teste dans les deux sens, comme la veille du lac :
qu'il crie quand le declencheur se tait, et qu'il se taise quand il n'y a
rien a dire - declencheur actif, jamais configure, ou API injoignable.
"""

from __future__ import annotations

import datetime as dt
import io
import json
from pathlib import Path

import pytest
import yaml

from emissair import declencheur
from emissair.cli import main

MAINTENANT = dt.datetime(2026, 12, 18, 12, 0, tzinfo=dt.UTC)


def _execution(*, il_y_a_heures: float, event: str = "workflow_dispatch", acteur: str = "User"):
    quand = MAINTENANT - dt.timedelta(hours=il_y_a_heures)
    return {
        "event": event,
        "created_at": quand.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "triggering_actor": {"login": "x", "type": acteur},
    }


class TestQuiEstExterne:
    def test_le_cron_tiers_est_externe(self):
        assert declencheur.est_externe(_execution(il_y_a_heures=1))

    def test_une_relance_de_la_veille_ne_compte_pas(self):
        # La veille relance la collecte avec GITHUB_TOKEN : acteur robot.
        assert not declencheur.est_externe(_execution(il_y_a_heures=1, acteur="Bot"))

    def test_un_passage_planifie_ne_compte_pas(self):
        # GitHub credite les passages planifies au dernier auteur : humain.
        assert not declencheur.est_externe(_execution(il_y_a_heures=1, event="schedule"))

    def test_la_plus_recente_est_retenue(self):
        executions = [
            _execution(il_y_a_heures=5),
            _execution(il_y_a_heures=0.5, acteur="Bot"),
            _execution(il_y_a_heures=2),
        ]
        attendu = MAINTENANT - dt.timedelta(hours=2)
        assert declencheur.derniere_collecte_externe(executions) == attendu


class TestVerdict:
    def test_actif(self):
        sain, message = declencheur.verdict(MAINTENANT - dt.timedelta(hours=1), MAINTENANT, 6)
        assert sain and "actif" in message

    def test_muet_au_dela_du_seuil(self):
        sain, message = declencheur.verdict(MAINTENANT - dt.timedelta(hours=7), MAINTENANT, 6)
        assert not sain
        assert "jeton" in message and "7.0 h" in message

    def test_jamais_configure_n_est_pas_une_panne(self):
        sain, message = declencheur.verdict(None, MAINTENANT, 6)
        assert sain and "sans objet" in message


def test_la_requete_vise_les_collectes_manuelles_des_trente_derniers_jours():
    vu = {}

    def ouvrir(demande, timeout):
        vu["url"] = demande.full_url
        vu["auth"] = demande.get_header("Authorization")
        vu["timeout"] = timeout
        return io.BytesIO(json.dumps({"workflow_runs": [{"id": 1}]}).encode())

    executions = declencheur.lire_executions("moi/depot", "jeton", MAINTENANT, ouvrir=ouvrir)

    assert executions == [{"id": 1}]
    assert vu["url"].startswith(
        "https://api.github.com/repos/moi/depot/actions/workflows/collect.yml/runs?"
    )
    assert "event=workflow_dispatch" in vu["url"]
    assert "created=%3E%3D2026-11-18" in vu["url"]
    assert vu["auth"] == "Bearer jeton"
    assert vu["timeout"] == declencheur.TIMEOUT


class TestCommande:
    @pytest.fixture
    def github(self, monkeypatch):
        monkeypatch.setenv("GITHUB_REPOSITORY", "moi/depot")
        monkeypatch.setenv("GH_TOKEN", "jeton")

    def _historique(self, monkeypatch, executions=None, erreur=None):
        def lire(depot, jeton, maintenant):
            if erreur:
                raise erreur
            return executions

        monkeypatch.setattr(declencheur, "lire_executions", lire)

    def test_hors_de_github_actions_rien_a_dire(self, monkeypatch):
        monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
        monkeypatch.delenv("GH_TOKEN", raising=False)
        assert main(["declencheur"]) == 0

    def test_un_declencheur_muet_fait_echouer_la_veille(self, github, monkeypatch):
        self._historique(monkeypatch, [_execution(il_y_a_heures=24 * 3)])
        assert main(["declencheur", "--max-silence-hours", "6"]) == 1

    def test_un_declencheur_actif_laisse_la_veille_verte(self, github, monkeypatch):
        recente = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=30)
        execution = {
            "event": "workflow_dispatch",
            "created_at": recente.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "triggering_actor": {"type": "User"},
        }
        self._historique(monkeypatch, [execution])
        assert main(["declencheur"]) == 0

    def test_une_api_injoignable_n_est_pas_la_panne_cherchee(self, github, monkeypatch):
        self._historique(monkeypatch, erreur=OSError("reseau"))
        assert main(["declencheur"]) == 0


def test_la_veille_lance_le_controle():
    racine = Path(__file__).resolve().parents[1]
    veille = yaml.safe_load((racine / ".github/workflows/veille.yml").read_text(encoding="utf-8"))
    etapes = [e for e in veille["jobs"]["fraicheur"]["steps"] if "declencheur" in e.get("run", "")]
    assert len(etapes) == 1
    assert etapes[0]["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert veille["permissions"]["actions"] in ("read", "write")
