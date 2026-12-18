"""Ce qui permet au projet de tourner seul : reprises, reparations, limites.

Chaque test correspond a une panne qui a demande une intervention humaine, ou
qui l'aurait fait.
"""

from __future__ import annotations

import argparse
import re
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pytest
import yaml

from emissair import storage
from emissair.commandes import pipeline
from emissair.commandes.codes import CODE_OK, CODE_VERDICT_QUALITE

DEPOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((DEPOT / ".github" / "workflows").glob("*.yml"))
TRAVAUX = [
    pytest.param(travail, id=f"{fichier.stem}-{nom}")
    for fichier in WORKFLOWS
    for nom, travail in yaml.safe_load(fichier.read_text(encoding="utf-8"))["jobs"].items()
]


# --- Ecrire sur R2 ---------------------------------------------------------
def test_un_refus_passager_du_stockage_est_reessaye(settings, monkeypatch):
    """12 decembre 2026 : un HTTP 400 isole a annule la publication d'une heure."""
    essais = []
    vraie = storage._ecrire_une_fois

    def capricieux(*args, **options):
        essais.append(1)
        if len(essais) < 3:
            raise OSError("HTTP status 400")
        return vraie(*args, **options)

    monkeypatch.setattr(storage, "_ecrire_une_fois", capricieux)
    storage.ecrire_json("sante.json", {"etat": "OK"}, settings)
    assert len(essais) == 3
    assert storage.lire_json("sante.json", settings) == {"etat": "OK"}


def test_une_panne_qui_dure_finit_par_se_dire(settings, monkeypatch):
    def en_panne(*_args, **_options):
        raise OSError("injoignable")

    monkeypatch.setattr(storage, "_ecrire_une_fois", en_panne)
    with pytest.raises(OSError, match="injoignable"):
        storage.ecrire_json("sante.json", {}, settings)


@pytest.mark.parametrize("prefixe", storage.RELEVES_HORAIRES)
def test_aucun_releve_horaire_ne_grossit_sans_fin(settings, prefixe):
    aujourd_hui = datetime.now(UTC).date()
    for age in (1, 400):
        cle = f"{prefixe}/ingest_date={aujourd_hui - timedelta(days=age)}/x.parquet"
        storage.write_parquet(cle.removeprefix("raw/"), pa.table({"a": [1]}), settings)
    assert storage.prune_old_states(180, settings) == 1
    assert len(storage.fichiers(prefixe, settings, recursif=True)) == 1


# --- Se reparer ------------------------------------------------------------
def _transformations(monkeypatch, settings, codes):
    appels = iter(codes)
    faits = []
    monkeypatch.setattr(pipeline, "get_settings", lambda: settings)
    monkeypatch.setattr(pipeline, "cmd_ingest_states", lambda _a: CODE_OK)
    monkeypatch.setattr("emissair.storage.object_age_seconds", lambda *_a, **_k: 0)
    for nom in ("air_quality", "fleet", "carburant", "weather"):
        monkeypatch.setattr(pipeline, f"_maybe_refresh_{nom}", lambda _s: None)
    monkeypatch.setattr(pipeline, "_maybe_ingest_adsblol", lambda _s: None)

    def transformer(_s):
        faits.append(settings.resolved_duckdb_path.exists())
        return next(appels)

    monkeypatch.setattr(pipeline, "_transformer", transformer)
    code = pipeline._pipeline(argparse.Namespace(with_reference=False))
    return code, faits


def test_un_verdict_fait_refaire_l_entrepot_depuis_le_lac(settings, monkeypatch):
    """12 decembre 2026 : neuf heures d'arret pour une ligne heritee d'un passage precedent."""
    settings.ensure_directories()
    settings.resolved_duckdb_path.write_bytes(b"herite")
    code, faits = _transformations(monkeypatch, settings, [CODE_VERDICT_QUALITE, CODE_OK])
    assert code == CODE_OK
    assert faits == [True, False], "le second essai doit partir d'un entrepot neuf"


def test_un_verdict_sur_un_entrepot_neuf_est_definitif(settings, monkeypatch):
    code, faits = _transformations(monkeypatch, settings, [CODE_VERDICT_QUALITE])
    assert (code, faits) == (CODE_VERDICT_QUALITE, [False])


# --- Les workflows ---------------------------------------------------------
@pytest.mark.parametrize("travail", TRAVAUX)
def test_un_travail_bloque_s_arrete_avant_la_collecte_suivante(travail):
    """Sans plafond, GitHub attend six heures, et la file de la collecte avec lui."""
    assert travail.get("timeout-minutes", 360) < 60


def test_rien_d_autre_ne_prend_la_file_de_la_collecte():
    """GitHub n'y garde qu'un passage en attente : un intrus en chasserait une collecte."""
    groupes = {
        f.stem: yaml.safe_load(f.read_text(encoding="utf-8"))["concurrency"]["group"]
        for f in WORKFLOWS
    }
    assert [nom for nom, groupe in groupes.items() if groupe == "collecte"] == ["collect"]


# --- Les dependances -------------------------------------------------------
def test_chaque_dependance_directe_a_une_version_exacte():
    nom = re.compile(r"^[A-Za-z0-9._-]+")
    projet = tomllib.loads((DEPOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    demandes = [*projet["dependencies"], *sum(projet["optional-dependencies"].values(), [])]
    figees = {
        ligne.split("==")[0]
        for ligne in (DEPOT / "contraintes.txt").read_text(encoding="utf-8").splitlines()
    }
    assert {nom.match(d)[0] for d in demandes} <= figees


def test_le_site_et_la_production_installent_les_versions_testees():
    for fichier in ("requirements.txt", "Dockerfile", ".github/actions/python/action.yml"):
        assert "-c contraintes.txt" in (DEPOT / fichier).read_text(encoding="utf-8"), fichier
