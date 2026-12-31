"""Point d'entree en ligne de commande d'Émissair.

Une seule commande pour tout le pipeline, de facon que le projet se pilote
de la meme maniere depuis un terminal, depuis Dagster ou depuis la CI.

    emissair ingest-states       # un snapshot du trafic -> couche bronze
    emissair ingest-airports     # rafraichit le referentiel aeroports
    emissair ingest-air-quality  # qualite de l'air autour des aeroports
    emissair ingest-weather      # meteo des journees inhabituelles
    emissair ingest-fleet        # base aeronefs + compagnies (type, operateur)
    emissair dbt build           # transforme + teste (dbt est appele ici)
    emissair pipeline            # ingestion + transformation, en une fois
    emissair dagster             # orchestrateur, avec etat persistant
    emissair info                # etat de l'entrepot et des quotas
    emissair dashboard           # lance le tableau de bord Streamlit
    emissair watchdog            # echoue si la collecte s'est arretee
    emissair declencheur         # echoue si le cron externe ne lance plus de collecte
    emissair publier-sante       # publie l'etat du pipeline en JSON sur le lac
    emissair archiver            # garde les totaux par heure au-dela de la retention
    emissair prevoir             # prevision du trafic a 24 h, archivee sur le lac
    emissair journal             # redige le Journal du ciel des journees refermees
    emissair backfill            # comble les trous de la serie (compte OpenSky requis)
    emissair model train         # entraine et enregistre le classifieur
    emissair model info          # decrit la version en service
    emissair model predict <adresses OACI>
    emissair ask "question"      # interroge l'entrepot via l'agent Claude
    emissair agent-eval          # note l'agent sur le jeu evals/cas.yaml
    emissair mcp                 # expose l'entrepot en serveur MCP (stdio)
"""

from __future__ import annotations

import argparse

from emissair.commandes import agent, collecte, exploitation, modele, outils, pipeline
from emissair.config import get_settings
from emissair.logging_conf import configure_logging

#: Dans l'ordre de l'aide.
THEMES = (collecte, exploitation, modele, pipeline, outils, agent)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="emissair",
        description="Pipeline de donnees sur le trafic aerien (OpenSky Network).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--log-level",
        default=None,
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Verbosite des journaux (defaut : SKYTRACE_LOG_LEVEL).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for theme in THEMES:
        theme.declarer(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(args.log_level or settings.log_level)

    return int(args.handler(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
