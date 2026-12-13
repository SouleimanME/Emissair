"""Rebâtir l'entrepôt depuis le lac LOCAL, et repérer un schéma en retard.

Ne sert jamais sur la démo publique, dont l'entrepôt arrive tout construit."""

from __future__ import annotations

import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import duckdb
import streamlit as st

from socle.reglages import LECTURE_DUCKDB, SETTINGS

#: Plafond de duree de CHAQUE etape d'une reconstruction, pour que la page rende
#: toujours la main. Mesure sur 509 Mo de lac : environ 100 s par `dbt build`.
REBUILD_TIMEOUT_SECONDS = 900

#: Plafond de memoire donne a DuckDB. Sans lui, il vise 80 % de la RAM de la
#: machine, pas du conteneur, et le processus est tue sans trace. Surchargeable
#: par la variable d'environnement du meme nom.
DUCKDB_MEMORY_LIMIT = "1500MB"

#: Modeles dbt executes en parallele, qui se PARTAGENT le plafond ci-dessus : sous
#: 1,5 Go, la reconstruction passe avec 2 threads et manque de memoire avec 4.
DBT_THREADS = "2"

#: Colonnes que le tableau de bord LIT et que l'entrepot doit donc porter.
#: Cette liste est la contrepartie de la promesse faite par les marts : si
#: l'une manque, ce n'est pas une requete a corriger, c'est un entrepot en
#: retard sur le code.
REQUIRED_COLUMNS = {
    "marts.fct_aircraft_positions": (
        "emergency_kind",
        "is_position_stale",
        "ingestion_region",
    ),
    "marts.dim_aircraft": ("airline_source",),
    "marts.fct_aircraft_predictions": (
        "predicted_commercial",
        "training_commercial_share",
        "score_for_this_aircraft",
    ),
}


def schema_drift() -> list[str]:
    """Colonnes attendues par le code et absentes de l'entrepot.

    POURQUOI CETTE VERIFICATION EXISTE. `fct_aircraft_positions` est
    incremental. Quand une colonne y est ajoutee, `on_schema_change =
    'append_new_columns'` l'ajoute bien a la table, mais laisse a NULL toutes
    les lignes deja presentes : dbt ne retro-remplit pas. Un test `not_null`
    sur cette colonne echoue alors sur l'historique entier, `dbt build`
    s'arrete, et TOUT l'aval est ignore - y compris les dimensions, qui
    restent a l'ancien schema.

    Le tableau de bord se retrouve alors devant un entrepôt à moitié à jour et
    plante sur une colonne manquante. C'est arrive en production : le code
    etait deploye, l'entrepot ne l'etait pas.

    La reponse est une reconstruction COMPLETE, pas un rattrapage : le lac est
    immuable et tout rebatir coute une dizaine de secondes.
    """
    chemin = SETTINGS.resolved_duckdb_path
    try:
        etat = chemin.stat()
        return list(_colonnes_absentes(chemin, etat.st_mtime_ns, etat.st_size))
    except (OSError, duckdb.Error):
        # Entrepot absent, verrouille ou illisible : ce n'est pas a cette fonction
        # de le diagnostiquer, elle repond simplement qu'elle ne sait pas.
        return []


@lru_cache(maxsize=1)
def _colonnes_absentes(chemin: Path, _modifie: int, _taille: int) -> tuple[str, ...]:
    """Une lecture par version du fichier : la page pose la question a chaque clic."""
    # La configuration de `load` : deux reglages differents sur un meme
    # fichier sont refuses par DuckDB, et la derive passerait inapercue.
    with duckdb.connect(str(chemin), read_only=True, config=LECTURE_DUCKDB) as connection:
        presentes: dict[str, set[str]] = {}
        for table, colonne in connection.execute(
            "select table_schema || '.' || table_name, column_name from information_schema.columns"
        ).fetchall():
            presentes.setdefault(table, set()).add(colonne)
    # Table absente : la reconstruction normale s'en charge.
    return tuple(
        f"{table}.{colonne}"
        for table, colonnes in REQUIRED_COLUMNS.items()
        if table in presentes
        for colonne in colonnes
        if colonne not in presentes[table]
    )


def _needs_rebuild() -> bool:
    duckdb_path = SETTINGS.resolved_duckdb_path
    # Reconstruire seulement si un fichier source est plus récent.
    states = sorted(SETTINGS.states_dir.rglob("*.parquet"))
    if not states:
        return False
    newest = max(path.stat().st_mtime for path in states)
    return (not duckdb_path.exists()) or duckdb_path.stat().st_mtime < newest


@st.cache_resource(show_spinner=False)
def ensure_warehouse_built(bucket: int) -> None:
    """Reconstruit les marts à partir du lac LOCAL si nécessaire.

    Jamais sur la démo publique : l'entrepôt y est construit par le collecteur
    et téléchargé (voir `assurer_entrepot`). Le rebâtir prend de 2 à 4 Go, et
    le conteneur en a moins de 3 : le site était coupé pour tout le monde.

    `bucket` est un compteur temporel : quand il change (toutes les
    REBUILD_INTERVAL_SECONDS), st.cache_resource rejoue la fonction.
    Il fait partie de la clé de cache - ne pas le préfixer d'un underscore.
    """
    _ = bucket  # sert uniquement de clé de cache

    manquantes = schema_drift()
    if not manquantes and not _needs_rebuild():
        return

    from skytrace.warehouse import tranches

    SETTINGS.ensure_directories()
    plafond = {
        "SKYTRACE_DUCKDB_MEMORY_LIMIT": os.environ.get(
            "SKYTRACE_DUCKDB_MEMORY_LIMIT", DUCKDB_MEMORY_LIMIT
        )
    }

    # La table de faits est le seul modele qui lit l'historique entier en une
    # instruction : 4,4 Go de pic sur 11,8 millions de lignes, et un echec
    # `Out of Memory` sous 3 Go meme avec le debordement sur disque. Quand elle
    # doit etre construite en entier (entrepot neuf, ou colonne manquante),
    # elle l'est par tranches : la memoire ne depend plus que de la tranche.
    # Voir src/skytrace/warehouse/tranches.py.
    par_tranches = bool(manquantes) or tranches.faits_absents(SETTINGS)
    if par_tranches:
        tranches.pre_remplir(
            SETTINGS,
            reconstruction_complete=bool(manquantes),
            env=plafond,
            timeout=REBUILD_TIMEOUT_SECONDS,
        )

    # Une colonne attendue et absente signifie que l'entrepot est en retard
    # sur le code. Une reconstruction incrementale ne rattraperait pas :
    # l'historique resterait a NULL sur les nouvelles colonnes, et le test
    # `not_null` ferait echouer le build, donc ignorer tout l'aval. On
    # reconstruit entierement, mais c'est `pre_remplir` qui s'en charge : le
    # `--full-refresh` ne doit PAS etre repete ici, sans quoi tout serait
    # relu d'un coup, ce que le decoupage existe pour eviter.
    complet = ["--full-refresh"] if manquantes and not par_tranches else []

    subprocess.run(
        [
            sys.executable,
            "-m",
            "dbt.cli.main",
            "build",
            *complet,
            "--threads",
            DBT_THREADS,
            "--project-dir",
            str(SETTINGS.dbt_project_dir),
            "--profiles-dir",
            str(SETTINGS.dbt_project_dir),
            "--target",
            SETTINGS.dbt_target,
        ],
        env={**os.environ, **SETTINGS.dbt_env(), **plafond},
        cwd=str(SETTINGS.dbt_project_dir),
        check=True,
        # SANS DELAI, UNE RECONSTRUCTION QUI COINCE FIGE LA PAGE POUR TOUJOURS.
        # dbt lit un lac distant : une connexion R2 qui pend ne rend jamais la
        # main, et Streamlit attend le sous-processus sans rien afficher.
        # L'utilisateur voit une page blanche eternelle, pire qu'une erreur.
        timeout=REBUILD_TIMEOUT_SECONDS,
    )
