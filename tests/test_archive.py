"""Archive des totaux par heure : ce qui reste quand la retention a tout purge.

Une journee mal archivee ne se rattrape pas : passe 180 jours, plus rien ne
permet de la recalculer. Les tests portent donc sur ce qui l'abimerait.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb
import pytest
import yaml

from emissair import archive, storage
from emissair.commandes import exploitation
from emissair.commandes.codes import CODE_ECHEC_PASSAGER, CODE_OK

COLLECT_YML = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "collect.yml"


def _entrepot(settings, debut: str, fin: str, positions: int = 10) -> None:
    """Les deux tables horaires, une ligne par heure de `debut` a `fin` comprises."""
    chemin = settings.resolved_duckdb_path
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(chemin)) as c:
        c.execute("set TimeZone = 'UTC'")
        c.execute("create schema if not exists marts")
        for table, heure in (
            ("fct_traffic_hourly", "traffic_hour"),
            ("fct_airport_activity", "activity_hour"),
        ):
            c.execute(
                f"create or replace table marts.{table} as "  # noqa: S608
                f"select h as {heure}, h::date as ingest_date, 'France' as pays, "
                "?::bigint as position_count from generate_series("
                "?::timestamptz, ?::timestamptz, interval 1 hour) t(h)",
                [positions, debut, fin],
            )


def _lire(settings, table: str, sql: str) -> list[tuple]:
    motif = (settings.resolved_data_dir / "archive" / table / "*.parquet").as_posix()
    with duckdb.connect() as c:
        c.execute("set TimeZone = 'UTC'")
        return c.execute(
            f"select {sql} from read_parquet('{motif}', union_by_name = true)"  # noqa: S608
        ).fetchall()


@pytest.mark.parametrize("table", archive.TABLES)
def test_les_journees_closes_sont_archivees_et_se_relisent(settings, table):
    _entrepot(settings, "2026-08-17 00:00+00", "2026-08-19 05:00+00")
    archive.archiver(settings)
    lignes = _lire(
        settings, table, "min(ingest_date)::varchar, max(ingest_date)::varchar, count(*)"
    )
    assert lignes == [("2026-08-17", "2026-08-18", 48)], "le 19 n'est pas fini : il attend"


def test_l_archive_survit_a_la_purge(settings):
    """La raison d'etre du module : l'entrepot oublie, l'archive non."""
    _entrepot(settings, "2026-08-17 00:00+00", "2026-08-20 05:00+00")
    archive.archiver(settings)
    # Six mois plus tard : l'entrepot ne connait plus que la fin fevrier.
    _entrepot(settings, "2027-02-20 00:00+00", "2027-02-22 05:00+00")
    archive.archiver(settings)
    storage.prune_old_states(180, settings)
    jours = _lire(settings, "fct_traffic_hourly", "count(distinct ingest_date), count(*)")
    assert jours == [(5, 5 * 24)]


def test_une_journee_archivee_n_est_pas_reecrite_par_un_entrepot_ampute(settings):
    """La purge coupe la plus vieille journee en son milieu : l'archive garde l'entiere."""
    _entrepot(settings, "2026-08-17 00:00+00", "2026-08-19 05:00+00")
    archive.archiver(settings)
    _entrepot(settings, "2026-08-17 15:00+00", "2026-08-19 06:00+00")
    for refaire in (False, True):
        archive.archiver(settings, refaire=refaire)
        assert _lire(settings, "fct_airport_activity", "count(*)") == [(48,)]


def test_refaire_remplace_une_journee_corrigee(settings):
    _entrepot(settings, "2026-08-17 00:00+00", "2026-08-18 05:00+00", positions=10)
    archive.archiver(settings)
    _entrepot(settings, "2026-08-17 00:00+00", "2026-08-18 05:00+00", positions=12)
    archive.archiver(settings)
    assert _lire(settings, "fct_traffic_hourly", "sum(position_count)") == [(240,)]
    archive.archiver(settings, refaire=True)
    assert _lire(settings, "fct_traffic_hourly", "sum(position_count)") == [(288,)]


def test_un_passage_sans_nouveau_jour_n_ecrit_rien(settings, monkeypatch):
    _entrepot(settings, "2026-08-17 00:00+00", "2026-08-19 05:00+00")
    assert archive.archiver(settings).fichiers_ecrits == 4
    monkeypatch.setattr(archive, "ecrire_flux", lambda *_a, **_k: pytest.fail("rien a ecrire"))
    bilan = archive.archiver(settings)
    assert (bilan.fichiers_ecrits, bilan.jours, str(bilan.premier)) == (0, 2, "2026-08-17")
    assert bilan.octets > 0


def test_un_fichier_vide_ne_passe_pas_pour_une_journee(settings):
    _entrepot(settings, "2026-08-17 00:00+00", "2026-08-18 05:00+00")
    vide = settings.resolved_data_dir / "archive" / "fct_traffic_hourly" / "2026-08-17.parquet"
    vide.parent.mkdir(parents=True)
    vide.touch()
    archive.archiver(settings)
    assert _lire(settings, "fct_traffic_hourly", "count(*)") == [(24,)]


def test_un_envoi_tronque_est_un_echec(settings, monkeypatch):
    _entrepot(settings, "2026-08-17 00:00+00", "2026-08-18 05:00+00")
    monkeypatch.setattr(
        archive, "ecrire_flux", lambda *_a, **_k: storage.WriteResult(uri="x", size_bytes=3)
    )
    with pytest.raises(OSError, match="tronque"):
        archive.archiver(settings)


# --- La commande et le passage horaire -------------------------------------
def test_la_commande_dit_ce_qu_elle_garde(settings, monkeypatch, capsys):
    _entrepot(settings, "2026-08-17 00:00+00", "2026-08-19 05:00+00")
    monkeypatch.setattr(exploitation, "get_settings", lambda: settings)
    assert exploitation.cmd_archiver(argparse.Namespace(refaire=False)) == CODE_OK
    sortie = capsys.readouterr().out
    assert "4 fichier(s)" in sortie
    assert "2026-08-17" in sortie and "2026-08-18" in sortie


def test_la_commande_echoue_sans_entrepot(settings, monkeypatch):
    monkeypatch.setattr(exploitation, "get_settings", lambda: settings)
    assert exploitation.cmd_archiver(argparse.Namespace(refaire=False)) == CODE_ECHEC_PASSAGER


def test_la_collecte_archive_apres_avoir_publie():
    """Un ennui d'archive ne doit priver ni le site ni le moniteur ; mais il doit se voir."""
    etapes = yaml.safe_load(COLLECT_YML.read_text(encoding="utf-8"))["jobs"]["collect"]["steps"]
    commandes = [etape.get("run", "") for etape in etapes]
    (rang,) = [i for i, c in enumerate(commandes) if c.strip() == "emissair archiver"]
    assert rang > max(i for i, c in enumerate(commandes) if "HEARTBEAT_URL" in c)
    assert not etapes[rang].get("continue-on-error")


def test_la_purge_ignore_l_archive():
    assert not any(p.startswith(archive.PREFIXE) for p in storage.RELEVES_HORAIRES)
