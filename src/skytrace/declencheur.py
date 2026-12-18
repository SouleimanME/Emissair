"""Le declencheur externe s'est-il tu ?

POURQUOI CE CONTROLE EXISTE. Le planificateur de GitHub n'honore le cron de
`collect.yml` qu'une a deux fois par jour. La collecte horaire tient donc a un
cron tiers qui appelle l'API GitHub avec un jeton personnel : du 10 au 18
decembre 2026, il a lance 183 collectes sur 199.

Ce jeton a une date d'expiration. Le jour ou il expire, rien n'echoue : le
cron GitHub et la veille continuent de lancer quelques collectes par jour, le
lac reste assez frais pour la veille, et le site se degrade sans bruit - une
prevision moins juste, des courbes trouees. Seule la question "a quand remonte
la derniere collecte lancee de l'exterieur ?" voit cette panne.

Une collecte lancee de l'exterieur se reconnait a deux traits : evenement
`workflow_dispatch` et declencheur humain. Celles que relance la veille portent
le robot `github-actions[bot]` ; les passages planifies, l'evenement
`schedule`.

Un depot sans declencheur externe ne doit pas sonner : si aucune collecte
externe n'apparait sur trente jours, le controle se declare sans objet.
"""

from __future__ import annotations

import datetime as dt
import json
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable

API = "https://api.github.com"
#: Meme version que `scripts/declencher_collecte.py`, meme date de peremption.
API_VERSION = "2022-11-28"
TIMEOUT = 30.0
WORKFLOW = "collect.yml"

#: Au-dela, un declencheur muet est tenu pour jamais configure.
FENETRE_JOURS = 30


def _instant(texte: str) -> dt.datetime:
    return dt.datetime.fromisoformat(texte.replace("Z", "+00:00"))


def est_externe(execution: dict) -> bool:
    """Vrai pour une collecte lancee a la main ou par le cron tiers."""
    acteur = execution.get("triggering_actor") or {}
    return execution.get("event") == "workflow_dispatch" and acteur.get("type") == "User"


def derniere_collecte_externe(executions: Iterable[dict]) -> dt.datetime | None:
    """Instant de la plus recente collecte lancee de l'exterieur, ou None."""
    return max((_instant(e["created_at"]) for e in executions if est_externe(e)), default=None)


def verdict(
    derniere: dt.datetime | None, maintenant: dt.datetime, seuil_heures: float
) -> tuple[bool, str]:
    """(sain, message). Un declencheur jamais vu n'est pas une panne."""
    if derniere is None:
        return True, (
            f"Aucune collecte lancee de l'exterieur depuis {FENETRE_JOURS} jours : "
            "pas de declencheur externe configure, controle sans objet."
        )
    heures = (maintenant - derniere).total_seconds() / 3600
    if heures > seuil_heures:
        return False, (
            f"Declencheur externe muet depuis {heures:.1f} h (seuil {seuil_heures:g} h). "
            "Son jeton GitHub a probablement expire : la collecte n'est plus horaire. "
            "Voir docs/surveillance-externe.md."
        )
    return True, f"Declencheur externe actif : derniere collecte lancee il y a {heures:.1f} h."


def lire_executions(
    depot: str,
    jeton: str,
    maintenant: dt.datetime,
    *,
    ouvrir: Callable = urllib.request.urlopen,
) -> list[dict]:
    """Les collectes `workflow_dispatch` des trente derniers jours (une page)."""
    depuis = (maintenant - dt.timedelta(days=FENETRE_JOURS)).date().isoformat()
    requete = urllib.parse.urlencode(
        {"event": "workflow_dispatch", "per_page": 100, "created": f">={depuis}"}
    )
    url = f"{API}/repos/{depot}/actions/workflows/{WORKFLOW}/runs?{requete}"
    demande = urllib.request.Request(  # noqa: S310 - hote constant, schema https
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {jeton}",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "skytrace-veille",
        },
    )
    with ouvrir(demande, timeout=TIMEOUT) as reponse:
        return json.load(reponse).get("workflow_runs", [])
