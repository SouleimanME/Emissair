"""Faire rédiger du JSON à Claude, hors de la boucle d'agent : briefing, journal, lecture.

Même contrat partout : des faits fournis, un schéma de sortie imposé, peu de
raisonnement (il s'agit de rédiger), un coût compté, et une erreur franche si
le modèle décline ou se fait couper.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from emissair.agent.loop import FALLBACK_BETA, Usage

#: Modèles sans repli côté serveur : le paramètre `fallbacks` y est refusé.
SANS_REPLI = {"claude-haiku-5-5"}


@dataclass
class Redacteur:
    """Un modèle, une consigne et un schéma. `usage` cumule ce que les appels ont coûté."""

    modele: str
    consigne: str
    schema: dict[str, Any]
    max_tokens: int
    client: Any = None
    usage: Usage = field(default_factory=Usage)

    def demander(self, messages: list[dict[str, Any]]) -> tuple[dict[str, Any], str]:
        """Un appel : le document rendu, et son texte brut pour la suite de l'échange."""
        if self.client is None:
            import anthropic

            self.client = anthropic.Anthropic()
        repli = {"betas": [FALLBACK_BETA], "fallbacks": "default"}
        reponse = self.client.beta.messages.create(
            model=self.modele,
            max_tokens=self.max_tokens,
            system=self.consigne,
            messages=messages,
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": self.schema},
            },
            **({} if self.modele in SANS_REPLI else repli),
        )
        self.usage.add(reponse.usage)
        if reponse.stop_reason == "refusal":
            raise RuntimeError("Rédaction déclinée par le modèle.")
        if reponse.stop_reason == "max_tokens":
            raise RuntimeError("Rédaction tronquée au plafond de jetons.")
        texte = next(b.text for b in reponse.content if b.type == "text")
        return json.loads(texte), texte

    @property
    def cout_usd(self) -> float | None:
        return self.usage.cost_usd(self.modele)
