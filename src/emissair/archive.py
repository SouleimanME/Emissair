"""Archive des totaux par heure : l'historique que la retention n'efface pas.

POURQUOI. Le lac et l'entrepot oublient tout ce qui a plus de 180 jours, totaux
par heure compris (`macros/purger_retention.sql`). La collecte a commence le
17 aout 2026 : des la mi-fevrier 2027, ses premieres journees disparaitraient,
et aucune comparaison d'une annee sur l'autre ne serait jamais possible.

CE QUE FAIT CE MODULE. Apres chaque passage, il copie sous `archive/` les
journees closes qui n'y sont pas encore : un fichier Parquet par table et par
jour. La purge ne parcourt pas ce prefixe. Cent vingt-cinq jours pesent 61 Mo,
soit environ 180 Mo par an.

Une journee archivee ne bouge plus. L'entrepot connait encore une journee
six mois apres sa cloture : un passage manque se rattrape au suivant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from emissair.logging_conf import get_logger
from emissair.storage import ecrire_flux, fichiers, stockage

if TYPE_CHECKING:
    from emissair.config import Settings

logger = get_logger(__name__)

#: A cote de `raw/`, que la purge parcourt et que dbt lit.
PREFIXE = "archive"

#: Les tables gardees. Toutes deux portent `ingest_date`, la journee UTC.
TABLES = ("fct_traffic_hourly", "fct_airport_activity")


@dataclass(frozen=True)
class Bilan:
    """Ce qu'un passage a ecrit, et ce que l'archive contient ensuite."""

    fichiers_ecrits: int
    jours: int
    premier: date | None
    dernier: date | None
    octets: int


def _cle(table: str, jour: date) -> str:
    return f"{PREFIXE}/{table}/{jour.isoformat()}.parquet"


def _archivees(table: str, settings: Settings) -> dict[date, int]:
    """Les journees deja archivees et leur poids. Un fichier vide ne compte pas."""
    return {
        date.fromisoformat(PurePosixPath(info.path).stem): info.size
        for info in fichiers(f"{PREFIXE}/{table}", settings)
        if info.path.endswith(".parquet") and info.size
    }


def _positions(donnees: pa.Table) -> int:
    return pc.sum(donnees["position_count"]).as_py() or 0


def _plus_complete_en_archive(cle: str, donnees: pa.Table, settings: Settings) -> bool:
    """Vrai si l'archive compte plus de positions : la purge a entame la journee."""
    fs, racine = stockage(settings)
    ancienne = pq.read_table(f"{racine}/{cle}", filesystem=fs, columns=["position_count"])
    return _positions(ancienne) > _positions(donnees)


def _ecrire(cle: str, donnees: pa.Table, settings: Settings) -> None:
    # Compose en memoire d'abord : une erreur d'encodage en cours d'envoi
    # laisserait un fichier tronque, que les passages suivants croiraient bon.
    tampon = pa.BufferOutputStream()
    pq.write_table(donnees, tampon, compression="zstd")
    corps = tampon.getvalue()
    ecrit = ecrire_flux(cle, lambda flux: flux.write(corps), settings)
    if ecrit.size_bytes != corps.size:
        raise OSError(f"archive tronquee : {cle}, {ecrit.size_bytes} octets sur {corps.size}")


def archiver(settings: Settings, *, refaire: bool = False) -> Bilan:
    """Archive les journees closes qui manquent ; rend l'etat de l'archive.

    Une journee est close quand l'entrepot en connait une plus recente.
    `refaire` reecrit aussi celles deja archivees, apres la correction d'un
    modele ; jamais quand l'entrepot en sait moins que l'archive.
    """
    import duckdb

    ecrits = 0
    with duckdb.connect(str(settings.resolved_duckdb_path), read_only=True) as connexion:
        connexion.execute("SET TimeZone = 'UTC'")
        for table in TABLES:
            # `table` vient de TABLES, une constante : rien d'exterieur dans le SQL.
            origine = f"marts.{table}"
            closes = connexion.execute(
                f"select distinct ingest_date from {origine} "  # noqa: S608
                f"where ingest_date < (select max(ingest_date) from {origine}) order by 1"
            ).fetchall()
            archivees = _archivees(table, settings)
            for (jour,) in closes:
                if jour in archivees and not refaire:
                    continue
                donnees = connexion.sql(
                    f"select * from {origine} where ingest_date = ? order by all",  # noqa: S608
                    params=[jour],
                ).to_arrow_table()
                cle = _cle(table, jour)
                if jour in archivees and _plus_complete_en_archive(cle, donnees, settings):
                    logger.warning("%s : l'archive est plus complete, conservee.", cle)
                    continue
                _ecrire(cle, donnees, settings)
                ecrits += 1

    contenu = [_archivees(table, settings) for table in TABLES]
    jours = sorted(set().union(*contenu))
    return Bilan(
        fichiers_ecrits=ecrits,
        jours=len(jours),
        premier=jours[0] if jours else None,
        dernier=jours[-1] if jours else None,
        octets=sum(sum(poids.values()) for poids in contenu),
    )
