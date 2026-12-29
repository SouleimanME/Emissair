"""Les enquêtes de l'astreinte, en table pour l'entrepôt de service.

La collecte lit les issues `astreinte` au moment de publier et les range dans
`pipeline.incidents`. La page Coulisses les montre, et le copilote peut y
répondre à « pourquoi la collecte a-t-elle échoué hier ? ». Lues sans
jeton si besoin : les issues d'un dépôt public le sont pour tous.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any

from emissair.astreinte.dossier import instant
from emissair.astreinte.github import GitHub
from emissair.astreinte.rapport import ETIQUETTE, lire_marque

INCIDENTS_MAX = 30

COLONNES = (
    ("numero", "integer"),
    ("titre", "varchar"),
    ("ouvert_le", "timestamptz"),
    ("ferme_le", "timestamptz"),
    ("categorie", "varchar"),
    ("confiance", "varchar"),
    ("lien", "varchar"),
)


def lire(env: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Les dernières issues de l'astreinte ; rien hors de GitHub Actions."""
    env = os.environ if env is None else env
    depot = env.get("GITHUB_REPOSITORY", "")
    if not depot:
        return []
    gh = GitHub(depot, env.get("GITHUB_TOKEN", ""))
    return [i | {"depot": depot} for i in gh.issues(ETIQUETTE, etat="all", nombre=INCIDENTS_MAX)]


def ligne(issue: dict[str, Any]) -> tuple[Any, ...] | None:
    """Une ligne de `pipeline.incidents`, ou rien si l'issue n'est pas de l'astreinte."""
    marque = lire_marque(issue.get("body"))
    ouvert = instant(issue.get("created_at"))
    lien = str(issue.get("html_url", ""))
    if marque is None or ouvert is None:
        return None
    if not lien.startswith(f"https://github.com/{issue.get('depot', '')}/issues/"):
        return None
    ferme: datetime | None = instant(issue.get("closed_at")) if issue.get("closed_at") else None
    return (
        int(issue["number"]),
        str(issue.get("title", ""))[:200],
        ouvert,
        ferme,
        marque.get("categorie"),
        marque.get("confiance"),
        lien,
    )
