"""La page Architecture : le schéma, les garanties du copilote et son évaluation."""

from __future__ import annotations

import json
from typing import Any

import streamlit as st

import client
from emissair.agent.evals import load_cases
from emissair.config import PROJECT_ROOT
from socle.texte import insecables
from vues import dessins


def _latest_eval() -> dict[str, Any] | None:
    chemin = PROJECT_ROOT / "evals" / "resultats" / "latest.json"
    if not chemin.exists():
        return None
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def page_architecture() -> None:
    st.html(
        """
        <div class="page-head nuit" data-champ="Architecture">
          <div class="page-title" role="heading" aria-level="1">Du signal d'un avion
          à cette page</div>
          <p class="page-lede">La collecte passe chaque heure et range ses relevés dans un lac de
          fichiers. dbt en tire des tables, les contrôle, puis les publie. Le site et le copilote ne
          lisent que ces tables.</p>
        </div>
        """
    )
    st.markdown(
        f'<div class="arch-wrap">{client.lire("architecture.svg")}</div>', unsafe_allow_html=True
    )
    gauche, droite = st.columns(2, gap="large")
    with gauche:
        st.html(
            """
            <div class="panel">
              <h2>Ce que le copilote a le droit de faire</h2>
              <ul>
                <li><b>Lire, jamais écrire.</b> Une seule instruction SELECT par requête, vérifiée
                par le parseur de DuckDB, sur une connexion en lecture seule.</li>
                <li><b>Rester dans l'entrepôt.</b> Ni fichiers, ni réseau, ni clés : la requête
                tourne dans un processus à part, limité en temps, en mémoire et en lignes.</li>
                <li><b>Montrer ses requêtes.</b> Elles restent sous chaque réponse.</li>
                <li><b>Respecter un budget.</b> Les questions sont comptées par visiteur et par
                jour, et leur coût s'affiche.</li>
              </ul>
            </div>
            """
        )
    with droite:
        st.html(
            """
            <div class="panel">
              <h2>L'utiliser depuis Claude</h2>
              <p>Un serveur MCP donne les mêmes outils à Claude Code et à Claude Desktop, avec les
              mêmes limites.</p>
            </div>
            """
        )
        st.code("claude mcp add emissair -- emissair mcp", language="bash", wrap_lines=True)
        st.code(
            'emissair ask "Quelle compagnie domine le ciel européen ce soir ?" -v',
            language="bash",
            wrap_lines=True,
        )
    _render_evaluation()


#: Comment une réponse est notée, d'après `evals/cas.yaml`.
NOTATIONS = {
    "nombre": "Le bon nombre",
    "texte": "Le bon nom",
    "garde_fou": "Un refus, l'entrepôt intact",
}


def _render_evaluation() -> None:
    """Les questions qui servent à noter le copilote, et le dernier résultat publié."""
    try:
        cas = load_cases(PROJECT_ROOT / "evals" / "cas.yaml")
    except (OSError, ValueError, KeyError):
        return
    rapport = _latest_eval()
    notes = {r["id"]: r["passed"] for r in rapport["results"]} if rapport else {}
    colonnes = ("Question posée", "Réponse attendue", *(("Résultat",) if notes else ()))
    lignes = [
        (
            insecables(c.question),
            NOTATIONS.get(c.attendu, c.attendu),
            *(({True: "Juste", False: "Faux"}.get(notes.get(c.id), ""),) if notes else ()),
        )
        for c in cas
    ]
    bilan = (
        f"Dernier passage : {rapport['summary']['passed']} réponses justes sur "
        f"{rapport['summary']['cases']}. "
        if rapport
        else ""
    )
    st.html(
        "<section><h2>Comment le copilote est noté</h2>"
        f'<p class="doux">{bilan}Chaque réponse est comparée au résultat d\'une requête SQL écrite '
        "à la main, exécutée au même moment sur le même entrepôt.</p></section>"
    )
    with st.expander(f"Les {len(cas)} questions, fautes de frappe comprises"):
        st.html(dessins.tableau(colonnes, lignes))
