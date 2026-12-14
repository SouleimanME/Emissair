"""Garde-fous de cout pour un agent expose publiquement.

La demo est publique et la cle API est celle du proprietaire du depot.
Sans plafond, un visiteur obstine - ou un robot - pourrait consommer le
budget d'un mois en une nuit. Quatre plafonds, qui ne protegent pas de la
meme chose :

- par SESSION : un visiteur pose quelques questions, pas cinquante. Mais
  recharger la page ouvre une session neuve : ce plafond ne suffit pas.
- par VISITEUR et par jour (son adresse reseau, jamais gardee en clair) : un
  seul visiteur ne peut pas priver les autres du copilote.
- par JOUR, tous visiteurs confondus, quel que soit le nombre de sessions
  ouvertes.
- en DOLLARS par jour : deux questions ne coutent pas la meme chose selon ce
  qu'elles demandent. C'est ce plafond-la qui borne la facture. Le cout
  maximal d'une question est RESERVE avant de la poser : vingt questions
  lancees a la meme seconde ne passent pas toutes sous le plafond.

Le compteur journalier vit en memoire du processus. Un redemarrage le remet
a zero : c'est accepte, Streamlit Cloud ne redemarre pas assez souvent pour
que cela change l'ordre de grandeur de la facture.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, date, datetime

#: Questions par session et par jour, valeurs par defaut de la demo.
DEFAULT_SESSION_LIMIT = 12
DEFAULT_VISITOR_LIMIT = 24
DEFAULT_DAILY_LIMIT = 150
#: Depense du jour au-dela de laquelle plus aucun appel n'est fait.
DEFAULT_DAILY_BUDGET_USD = 3.0
#: Cout au-dela duquel une question est arretee, et qu'elle reserve au depart.
QUESTION_MAX_USD = 0.30


def _aujourdhui() -> date:
    return datetime.now(UTC).date()


class DailyQuota:
    """Compteur journalier partage entre toutes les sessions, sur de fils."""

    def __init__(self, limit: int, today: Callable[[], date] = _aujourdhui) -> None:
        self.limit = limit
        self._today = today
        self._lock = threading.Lock()
        self._day = today()
        self._used = 0

    def _roll(self) -> None:
        jour = self._today()
        if jour != self._day:
            self._day, self._used = jour, 0

    def try_consume(self) -> bool:
        """Reserve une question. Faux si le plafond du jour est atteint."""
        with self._lock:
            self._roll()
            if self._used >= self.limit:
                return False
            self._used += 1
            return True

    def remaining(self) -> int:
        with self._lock:
            self._roll()
            return max(0, self.limit - self._used)


class QuotaParVisiteur:
    """Questions du jour de chaque visiteur, designe par une cle opaque."""

    def __init__(self, limit: int, today: Callable[[], date] = _aujourdhui) -> None:
        self.limit = limit
        self._today = today
        self._lock = threading.Lock()
        self._day = today()
        self._used: dict[str, int] = {}

    def remaining(self, visiteur: str) -> int:
        with self._lock:
            if (jour := self._today()) != self._day:
                self._day, self._used = jour, {}
            return max(0, self.limit - self._used.get(visiteur, 0))

    def consume(self, visiteur: str) -> None:
        with self._lock:
            self._used[visiteur] = self._used.get(visiteur, 0) + 1


class DailySpend:
    """Ce que la demo a depense aujourd'hui en appels au modele, par usage.

    Meme portee que `DailyQuota` : la memoire du processus, remise a zero
    chaque jour et a chaque redemarrage. C'est dit tel quel sur la page de
    sante, qui l'affiche comme « depuis le dernier redemarrage » : un
    compteur plus durable demanderait a la demo publique d'ecrire sur le
    lac, et elle n'en a pas besoin pour autre chose.
    """

    def __init__(self, today: Callable[[], date] = _aujourdhui) -> None:
        self._today = today
        self._lock = threading.Lock()
        self._day = today()
        self._usages: dict[str, dict[str, float]] = {}

    def add(self, usage: str, cost_usd: float | None) -> None:
        with self._lock:
            if (jour := self._today()) != self._day:
                self._day, self._usages = jour, {}
            ligne = self._usages.setdefault(usage, {"appels": 0, "cout_usd": 0.0})
            ligne["appels"] += 1
            ligne["cout_usd"] += cost_usd or 0.0

    def reserver(self, usage: str, montant: float, plafond: float) -> bool:
        """Compte `montant` d'avance, s'il tient sous le plafond du jour."""
        with self._lock:
            if (jour := self._today()) != self._day:
                self._day, self._usages = jour, {}
            if sum(u["cout_usd"] for u in self._usages.values()) + montant > plafond:
                return False
            ligne = self._usages.setdefault(usage, {"appels": 0, "cout_usd": 0.0})
            ligne["appels"] += 1
            ligne["cout_usd"] += montant
            return True

    def regler(self, usage: str, reserve: float, reel: float) -> None:
        """Remplace une reservation par ce que l'appel a vraiment coute."""
        with self._lock:
            # Reserve avant minuit, regle apres : la ligne n'existe plus.
            if ligne := self._usages.get(usage):
                ligne["cout_usd"] = max(0.0, ligne["cout_usd"] + reel - reserve)

    def total(self) -> float:
        """Les dollars depenses aujourd'hui, tous usages confondus."""
        return sum(ligne["cout_usd"] for ligne in self.snapshot().values())

    def snapshot(self) -> dict[str, dict[str, float]]:
        with self._lock:
            if self._today() != self._day:
                return {}
            return {usage: dict(ligne) for usage, ligne in self._usages.items()}
