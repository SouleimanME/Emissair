"""Ce qui borne l'usage public de Claude : questions, dépense, visiteurs.

La clé d'API est celle du propriétaire du dépôt, et la page est ouverte à
tous. Les compteurs sont dans `emissair.agent.quota` ; ici, on les partage
entre les sessions et on décide si une question peut partir.
"""

from __future__ import annotations

import hashlib
import ipaddress
import os
import secrets
from collections.abc import Callable
from typing import Any

import streamlit as st

from emissair.agent.quota import (
    DEFAULT_DAILY_BUDGET_USD,
    DEFAULT_DAILY_LIMIT,
    DEFAULT_SESSION_LIMIT,
    DEFAULT_VISITOR_LIMIT,
    QUESTION_MAX_USD,
    DailyQuota,
    DailySpend,
    QuotaParVisiteur,
)


def _nombre_env(nom: str, defaut: float) -> float:
    try:
        return float(os.environ.get(nom, defaut))
    except ValueError:
        return defaut


#: Lectures de graphiques par jour, tous visiteurs confondus.
LECTURES_PAR_JOUR = 300

#: Longueur d'une question. Le champ la limite à l'écran, le serveur la vérifie.
QUESTION_CARACTERES_MAX = 500

#: Jetons par étape de la démo : une réponse tient en bien moins.
JETONS_PAR_ETAPE = 8_000

#: Compté en plus quand un visiteur coupe un appel dont on ne saura pas le coût.
APPEL_COUPE_USD = 0.05

QUESTIONS_EPUISEES = (
    "Le nombre de questions prévu pour la démonstration est atteint. "
    "Le compteur repart demain ; le reste du site reste ouvert."
)

SESSION_LIMIT = int(_nombre_env("SKYTRACE_AGENT_SESSION_LIMIT", DEFAULT_SESSION_LIMIT))


@st.cache_resource(show_spinner=False)
def _partage(nom: str, version: int, _creer: Callable[[], Any]) -> Any:
    """Un objet pour tout le processus, donc pour toutes les sessions.

    `version` est l'identité de sa classe : une poussée recharge le code sans
    redémarrer (voir `socle/fraicheur.py`), et l'objet gardé, lui, resterait
    de l'ancienne classe, sans les méthodes que le nouveau code lui demande.
    """
    _ = nom, version
    return _creer()


def daily_quota() -> DailyQuota:
    """Les questions du jour, tous visiteurs confondus."""
    limite = int(_nombre_env("SKYTRACE_AGENT_DAILY_LIMIT", DEFAULT_DAILY_LIMIT))
    return _partage("questions", id(DailyQuota), lambda: DailyQuota(limite))


def daily_spend() -> DailySpend:
    """Dépense du jour en appels au modèle, partagée par toutes les sessions."""
    return _partage("depense", id(DailySpend), DailySpend)


def quota_lectures() -> DailyQuota:
    """À part : cliquer sur les graphiques ne doit pas épuiser les questions."""
    return _partage("lectures", id(DailyQuota), lambda: DailyQuota(LECTURES_PAR_JOUR))


def quota_visiteurs() -> QuotaParVisiteur:
    limite = int(_nombre_env("SKYTRACE_AGENT_VISITOR_LIMIT", DEFAULT_VISITOR_LIMIT))
    return _partage("visiteurs", id(QuotaParVisiteur), lambda: QuotaParVisiteur(limite))


@st.cache_resource(show_spinner=False)
def _sel() -> str:
    """Tiré au démarrage : sans lui, une empreinte ne dit plus rien de l'adresse."""
    return secrets.token_hex(16)


def adresse_publique(directe: str | None, relais: str | None) -> str | None:
    """L'adresse du visiteur, ou None si on ne voit que celle de l'hébergeur.

    Chaque relais AJOUTE à droite de `X-Forwarded-For` ; ce qu'un visiteur y
    écrit lui-même reste à gauche. On lit donc de droite à gauche. En IPv6, un
    abonné dispose d'un /64 entier : c'est lui qu'on retient.
    """
    for brut in [directe, *reversed((relais or "").split(","))]:
        try:
            adresse = ipaddress.ip_address((brut or "").strip())
        except ValueError:
            continue
        if adresse.is_global:
            if adresse.version == 6:
                return str(ipaddress.ip_network((adresse, 64), strict=False))
            return str(adresse)
    return None


def visiteur() -> str | None:
    """Une empreinte du visiteur, la même d'un onglet à l'autre. L'adresse n'est pas gardée."""
    try:
        adresse = adresse_publique(st.context.ip_address, st.context.headers.get("X-Forwarded-For"))
    except Exception:  # noqa: BLE001 - hors contexte de requête
        return None
    return hashlib.sha256((_sel() + adresse).encode()).hexdigest()[:16] if adresse else None


def questions_restantes() -> int:
    """Ce que CE visiteur peut encore demander, tous plafonds confondus.

    Le compte de la session n'est pas la longueur de la conversation : en
    ouvrir une nouvelle ne rend pas de questions.
    """
    reste = [SESSION_LIMIT - st.session_state.get("copilot_posees", 0), daily_quota().remaining()]
    if qui := visiteur():
        reste.append(quota_visiteurs().remaining(qui))
    return max(0, min(reste))


def prendre_une_question() -> str | None:
    """Réserve une question et son coût maximal. Rend la raison d'un refus."""
    if questions_restantes() == 0:
        return QUESTIONS_EPUISEES
    if not daily_spend().reserver("questions", QUESTION_MAX_USD, plafond_du_jour()):
        return (
            "Le budget de la démonstration est atteint, ou réservé par d'autres questions "
            "en cours. Réessayez dans une minute, sinon demain."
        )
    if not daily_quota().try_consume():
        daily_spend().regler("questions", QUESTION_MAX_USD, 0.0)
        return QUESTIONS_EPUISEES
    st.session_state["copilot_posees"] = st.session_state.get("copilot_posees", 0) + 1
    if qui := visiteur():
        quota_visiteurs().consume(qui)
    return None


def plafond_du_jour() -> float:
    return _nombre_env("SKYTRACE_AGENT_DAILY_BUDGET_USD", DEFAULT_DAILY_BUDGET_USD)


def budget_epuise() -> bool:
    """Vrai quand la dépense du jour atteint le plafond : plus aucun appel n'est fait."""
    return daily_spend().total() >= plafond_du_jour()
