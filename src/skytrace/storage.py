"""Ecriture dans le lac de donnees : disque local ou Cloudflare R2.

Un seul point de passage pour ecrire un fichier Parquet dans la couche
bronze. Selon la configuration, la destination est le disque local ou un
bucket R2 (stockage objet compatible S3). Le reste du code d'ingestion
ignore ce choix : il fournit une cle relative (ex.
"opensky_states/ingest_date=.../states_123.parquet") et une table Arrow.

L'entrepot DuckDB, lui, reste toujours local : seul le lac brut peut vivre
sur R2. C'est ce qui permet de passer a l'echelle (monde, haute frequence)
sans faire exploser le depot git.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from pyarrow.fs import FileInfo, FileSelector, FileSystem, FileType, LocalFileSystem
from tenacity import (
    Retrying,
    before_sleep_log,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from skytrace.config import Settings, get_settings
from skytrace.logging_conf import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class WriteResult:
    uri: str
    size_bytes: int


def stockage(settings: Settings | None = None) -> tuple[FileSystem, str]:
    """Le systeme de fichiers et sa racine : le bucket R2, ou le dossier de donnees local.

    Le SEUL endroit qui distingue les deux. Partout ailleurs, un chemin est
    `f"{racine}/{cle}"`, et le lac brut vit sous `raw/`.
    """
    settings = settings or get_settings()
    if not settings.uses_r2:
        return LocalFileSystem(), settings.resolved_data_dir.as_posix()

    from pyarrow.fs import S3FileSystem

    fs = S3FileSystem(
        access_key=settings.r2_access_key_id,
        secret_key=settings.r2_secret_access_key,
        endpoint_override=settings.r2_endpoint,
        scheme="https",
        region="auto",
    )
    return fs, settings.r2_bucket or ""


def ecrire_flux(cle: str, ecriture, settings: Settings | None, **options) -> WriteResult:
    """Ouvre `cle` en ecriture, la confie a `ecriture(flux)`, et rend l'URI et la taille.

    Reessaye : R2 refuse parfois un envoi valable (HTTP 400 ou 5xx passager), et un
    objet s'ecrit en entier ou pas du tout. `ecriture` peut donc etre rappelee.
    """
    settings = settings or get_settings()
    for essai in Retrying(
        retry=retry_if_exception_type(OSError),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=settings.retry_backoff_seconds, max=30),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    ):
        with essai:
            return _ecrire_une_fois(cle, ecriture, settings, **options)
    raise AssertionError("inatteignable")


def _ecrire_une_fois(cle: str, ecriture, settings: Settings, **options) -> WriteResult:
    fs, racine = stockage(settings)
    chemin = f"{racine}/{cle}"
    en_local = isinstance(fs, LocalFileSystem)
    if en_local:
        fs.create_dir(chemin.rpartition("/")[0])
    with fs.open_output_stream(chemin, **options) as flux:
        ecriture(flux)
    uri = str(Path(chemin)) if en_local else f"s3://{chemin}"
    return WriteResult(uri=uri, size_bytes=fs.get_file_info(chemin).size)


def ecrire_json(
    cle: str, document: Any, settings: Settings | None = None, *, indent: int = 1
) -> WriteResult:
    """Ecrit un document JSON. `cle` part de la RACINE du stockage, pas de `raw/`."""
    corps = json.dumps(document, ensure_ascii=False, indent=indent).encode()
    type_json = {"Content-Type": "application/json"}
    return ecrire_flux(cle, lambda flux: flux.write(corps), settings, metadata=type_json)


def lire_json(cle: str, settings: Settings | None = None) -> Any | None:
    """Relit un document JSON, ou rend None s'il n'existe pas. Une panne de lecture LEVE."""
    fs, racine = stockage(settings)
    try:
        with fs.open_input_stream(f"{racine}/{cle}") as flux:
            return json.loads(flux.read())
    except FileNotFoundError:
        return None


def fichiers(
    prefixe: str, settings: Settings | None = None, *, recursif: bool = False
) -> list[FileInfo]:
    """Les fichiers sous un prefixe (chemin, taille, date d'ecriture), sans en lire aucun."""
    fs, racine = stockage(settings)
    ou = FileSelector(f"{racine}/{prefixe}", allow_not_found=True, recursive=recursif)
    return [info for info in fs.get_file_info(ou) if info.type == FileType.File]


def write_parquet(
    key: str, table: pa.Table, settings: Settings | None = None, *, compression: str = "zstd"
) -> WriteResult:
    """Ecrit une table Arrow dans le lac, sous une cle relative a `raw/`."""
    ecrit = ecrire_flux(
        f"raw/{key}", lambda flux: pq.write_table(table, flux, compression=compression), settings
    )
    logger.info(
        "Ecrit %d lignes -> %s (%.1f Ko)", table.num_rows, ecrit.uri, ecrit.size_bytes / 1024
    )
    return ecrit


def read_parquet(key: str, settings: Settings | None = None) -> pa.Table | None:
    """Lit une table du lac, ou rend None si elle n'existe pas encore.

    Pour les fichiers que l'ingestion complete au fil de l'eau (lire, ajouter,
    reecrire) : un fichier absent n'est pas une erreur, c'est le debut.
    """
    fs, racine = stockage(settings)
    chemin = f"{racine}/raw/{key}"
    if fs.get_file_info(chemin).type == FileType.NotFound:
        return None
    return pq.read_table(chemin, filesystem=fs)


def object_age_seconds(key: str, settings: Settings | None = None) -> float | None:
    """Age (en secondes) d'un objet du lac, ou None s'il n'existe pas.

    Interroge le lac et non des fichiers locaux : un runner ephemere, qui n'en
    a pas, re-telechargerait sinon chaque referentiel a chaque execution.
    """
    fs, racine = stockage(settings)
    info = fs.get_file_info(f"{racine}/raw/{key}")
    if info.type == FileType.NotFound or info.mtime is None:
        return None
    return time.time() - info.mtime.timestamp()


def releves(settings: Settings | None = None) -> list[FileInfo]:
    """Les fichiers de positions du lac ; aucun s'il est vide ou injoignable."""
    try:
        infos = fichiers("raw/opensky_states", settings, recursif=True)
    except OSError:
        return []
    return [info for info in infos if info.path.endswith(".parquet")]


def newest_snapshot_age_seconds(settings: Settings | None = None) -> float | None:
    """Age du releve de trafic le plus recent du lac, ou None s'il n'y en a pas.

    On regarde le LAC et non l'entrepot : un entrepot frais, reconstruit a
    partir d'un lac fige, donnerait l'illusion que tout va bien.
    """
    dates = [info.mtime.timestamp() for info in releves(settings) if info.mtime is not None]
    return time.time() - max(dates) if dates else None


def date_de_partition(chemin: str) -> date | None:
    """La date `ingest_date=AAAA-MM-JJ` d'un chemin du lac."""
    trouve = re.search(r"ingest_date=(\d{4}-\d{2}-\d{2})", chemin)
    return date.fromisoformat(trouve[1]) if trouve else None


#: Les releves horaires, une partition par jour : tout ce qui grossit sans fin.
RELEVES_HORAIRES = ("raw/opensky_states", "raw/adsblol", "raw/adsblol_interrogations")


def prune_old_states(keep_days: int, settings: Settings | None = None) -> int:
    """Supprime les releves horaires plus vieux que `keep_days` jours ; rend leur nombre.

    Borne le stockage pour rester sous le palier gratuit R2. Les referentiels,
    petits et rafraichis par ecrasement, ne sont pas concernes.
    """
    if keep_days <= 0:
        return 0
    limite = (datetime.now(UTC) - timedelta(days=keep_days)).date()
    perimes = [
        info.path
        for prefixe in RELEVES_HORAIRES
        for info in fichiers(prefixe, settings, recursif=True)
        if (jour := date_de_partition(info.path)) and jour < limite
    ]
    fs, _ = stockage(settings)
    for chemin in perimes:
        fs.delete_file(chemin)
    if perimes:
        logger.info("Retention : %d releves de plus de %d j supprimes", len(perimes), keep_days)
    return len(perimes)


def check_connectivity(settings: Settings | None = None) -> str:
    """Valide l'acces au lac : ecrit puis relit un petit objet temoin.

    Sert a verifier des identifiants R2 fraichement crees.
    """
    cle = "_healthcheck/probe.parquet"
    ecrit = write_parquet(cle, pa.table({"ok": [1]}), settings)
    relu = read_parquet(cle, settings)
    assert relu is not None and relu.num_rows == 1  # noqa: S101 - controle interne de sante
    return ecrit.uri


#: Cle du document de sante, a la racine du lac et non sous `raw/`, que dbt lit
#: avec des motifs larges : un document d'exploitation n'est pas de la donnee.
HEALTH_KEY = "sante.json"

#: Au-dela, le document public annonce la collecte a l'arret. Large a dessein :
#: la veille (`veille.yml`) l'a deja relancee trois fois quand on en arrive la.
HEALTH_STALE_AFTER_HOURS = 10


def build_health_document(settings: Settings | None = None) -> dict:
    """Etat du pipeline, tel qu'un tiers peut le lire sans identifiants.

    Le contenu est deliberement plat et stable : c'est un contrat public.
    Ajouter une cle est sans danger, en renommer une casse les lecteurs.
    """
    age = newest_snapshot_age_seconds(settings)
    maintenant = datetime.now(UTC)

    if age is None:
        etat, age_heures = "AUCUNE_DONNEE", None
    else:
        age_heures = round(age / 3600, 2)
        etat = "OK" if age_heures <= HEALTH_STALE_AFTER_HOURS else "COLLECTE_A_L_ARRET"

    return {
        "etat": etat,
        "publie_le": maintenant.isoformat(timespec="seconds"),
        "dernier_releve_il_y_a_heures": age_heures,
        "seuil_heures": HEALTH_STALE_AFTER_HOURS,
        # AVERTISSEMENT DESTINE AU LECTEUR, ET IL EST ESSENTIEL. Ce document
        # est un fichier statique : il ne se reevalue pas tout seul. Si la
        # collecte s'arrete, plus personne ne le reecrit et il se fige sur
        # son dernier contenu - donc sur "OK". Un moniteur qui se contente
        # d'y chercher le mot OK ne verra jamais l'arret qu'il est cense
        # detecter. Il faut comparer `publie_le` a l'heure courante, ce que
        # les moniteurs par mot-cle ne savent pas faire.
        "avertissement": (
            "Document statique : il se fige si la publication s'arrete. "
            "Comparer publie_le a l'heure courante ; ne pas se fier au seul champ etat."
        ),
    }


def publish_health(settings: Settings | None = None) -> WriteResult:
    """Publie le document de sante a la racine du lac.

    Ecrit en JSON et non en Parquet : la cible est un lecteur HTTP quelconque
    - un moniteur, un navigateur, une page d'etat - qui n'a ni pyarrow ni
    identifiants R2. Le fichier n'est lisible publiquement que si le bucket
    expose une adresse publique, ce qui se configure chez Cloudflare et non
    ici ; sans cela il reste ecrit, mais prive.
    """
    ecrit = ecrire_json(HEALTH_KEY, build_health_document(settings), settings, indent=2)
    logger.info("Sante publiee -> %s (%d octets)", ecrit.uri, ecrit.size_bytes)
    return ecrit
