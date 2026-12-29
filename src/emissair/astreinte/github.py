"""L'API REST de GitHub, réduite à ce que l'astreinte lit et écrit.

Bibliothèque standard seulement : la fermeture des issues tourne après chaque
collecte réussie, sans rien installer.

Le journal d'un job est servi par une redirection vers un stockage tiers. On
ne la suit pas automatiquement : `urllib` y renverrait l'en-tête
`Authorization`, et donc le jeton, à un autre hôte.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

API = "https://api.github.com"
DEPOT = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
#: Un journal de job tient en quelques centaines de kilo-octets ; au-delà, on coupe.
JOURNAL_MAX = 20_000_000

#: (méthode, adresse, en-têtes, corps) -> (statut, en-têtes, contenu)
Transport = Callable[[str, str, dict[str, str], bytes | None], tuple[int, dict[str, str], bytes]]


class GitHubError(RuntimeError):
    def __init__(self, statut: int, message: str) -> None:
        super().__init__(f"GitHub a répondu {statut} : {message}")
        self.statut = statut


class _SansRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def _transport(
    methode: str, adresse: str, entetes: dict[str, str], corps: bytes | None
) -> tuple[int, dict[str, str], bytes]:
    if not adresse.startswith("https://"):
        raise ValueError("adresse non chiffrée refusée")
    requete = urllib.request.Request(adresse, data=corps, headers=entetes, method=methode)  # noqa: S310
    ouvreur = urllib.request.build_opener(_SansRedirection)
    try:
        with ouvreur.open(requete, timeout=30) as reponse:
            return reponse.status, dict(reponse.headers), reponse.read(JOURNAL_MAX)
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read(100_000)


class GitHub:
    def __init__(self, depot: str, jeton: str = "", *, transport: Transport | None = None) -> None:
        if not DEPOT.fullmatch(depot):
            raise ValueError(f"dépôt invalide : {depot!r}")
        self.depot = depot
        self.jeton = jeton
        self.transport = transport or _transport

    def _envoyer(self, methode: str, chemin: str, corps: Any = None) -> tuple[int, dict, bytes]:
        entetes = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "emissair-astreinte",
        }
        if self.jeton:
            entetes["Authorization"] = f"Bearer {self.jeton}"
        donnees = None
        if corps is not None:
            donnees = json.dumps(corps).encode()
            entetes["Content-Type"] = "application/json"
        return self.transport(methode, API + chemin, entetes, donnees)

    def _json(self, methode: str, chemin: str, corps: Any = None) -> Any:
        statut, _, contenu = self._envoyer(methode, chemin, corps)
        if statut >= 400:
            raise GitHubError(statut, contenu[:300].decode(errors="replace"))
        return json.loads(contenu) if contenu else None

    def _depot(self, suite: str) -> str:
        return f"/repos/{self.depot}/{suite}"

    # -- Actions ------------------------------------------------------------
    def execution(self, numero: int) -> dict:
        return self._json("GET", self._depot(f"actions/runs/{int(numero)}"))

    def travaux(self, numero: int) -> list[dict]:
        return self._json("GET", self._depot(f"actions/runs/{int(numero)}/jobs"))["jobs"]

    def executions(
        self, workflow: int, *, autour: datetime, branche: str = "main", jours: int = 2
    ) -> list[dict]:
        """Les exécutions terminées d'un workflow à `jours` près, des plus récentes aux plus anciennes."""
        fenetre = "..".join(
            (autour + timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%SZ") for d in (-jours, jours)
        )
        requete = urllib.parse.urlencode(
            {"branch": branche, "status": "completed", "created": fenetre, "per_page": 100}
        )
        chemin = self._depot(f"actions/workflows/{int(workflow)}/runs?{requete}")
        return self._json("GET", chemin)["workflow_runs"]

    def journal(self, travail: int) -> str:
        """Le journal brut d'un job, une ligne horodatée par ligne."""
        statut, entetes, contenu = self._envoyer(
            "GET", self._depot(f"actions/jobs/{int(travail)}/logs")
        )
        if statut in {301, 302, 303, 307, 308}:
            cible = {k.lower(): v for k, v in entetes.items()}.get("location", "")
            # Sans jeton : l'adresse signée suffit, et le jeton ne quitte pas GitHub.
            statut, _, contenu = self.transport("GET", cible, {"User-Agent": "emissair"}, None)
        if statut >= 400:
            raise GitHubError(statut, "journal indisponible")
        return contenu.decode("utf-8", errors="replace")

    def comparer(self, base: str, tete: str) -> dict:
        if not (re.fullmatch(r"[0-9a-f]{7,40}", base) and re.fullmatch(r"[0-9a-f]{7,40}", tete)):
            raise ValueError("empreintes de commit invalides")
        return self._json("GET", self._depot(f"compare/{base}...{tete}"))

    # -- Issues -------------------------------------------------------------
    def issues(self, etiquette: str, *, etat: str = "open", nombre: int = 50) -> list[dict]:
        requete = urllib.parse.urlencode(
            {"labels": etiquette, "state": etat, "per_page": int(nombre)}
        )
        resultat = self._json("GET", self._depot(f"issues?{requete}"))
        # L'API des issues rend aussi les pull requests.
        return [i for i in resultat if "pull_request" not in i]

    def creer_etiquette(self, nom: str, couleur: str, description: str) -> None:
        statut, _, contenu = self._envoyer(
            "POST",
            self._depot("labels"),
            {"name": nom, "color": couleur, "description": description},
        )
        if statut >= 400 and statut != 422:  # 422 : elle existe déjà
            raise GitHubError(statut, contenu[:300].decode(errors="replace"))

    def creer_issue(self, titre: str, corps: str, etiquettes: list[str]) -> dict:
        return self._json(
            "POST", self._depot("issues"), {"title": titre, "body": corps, "labels": etiquettes}
        )

    def commenter(self, numero: int, corps: str) -> None:
        self._json("POST", self._depot(f"issues/{int(numero)}/comments"), {"body": corps})

    def fermer(self, numero: int) -> None:
        self._json(
            "PATCH",
            self._depot(f"issues/{int(numero)}"),
            {"state": "closed", "state_reason": "completed"},
        )
