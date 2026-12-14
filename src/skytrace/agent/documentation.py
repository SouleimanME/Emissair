"""La documentation du projet, lisible par l'agent section par section.

POURQUOI. Un visiteur ne demande pas que des chiffres : "pourquoi DuckDB ?",
"comment le CO2 est-il estime ?", "que se passe-t-il si une collecte echoue ?".
Les reponses sont deja ecrites dans `docs/`. Les resumer dans la consigne en
ferait une seconde version, qui vieillirait ; les y copier couterait des
dizaines de milliers de jetons a chaque question. L'agent recoit donc le
SOMMAIRE (les noms de sections, dans la definition de l'outil) et ouvre la
section dont il a besoin.

Les modes d'emploi reserves au proprietaire du depot (comptes, jetons, mise en
service) ne sont pas proposes : ils n'apprennent rien a un visiteur.
"""

from __future__ import annotations

import posixpath
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

DEPOT = "https://github.com/SouleimanME/skytrace/blob/main/"

#: Nom donne a l'agent -> fichier du depot.
PAGES = {
    "presentation": "README.md",
    "architecture": "docs/architecture.md",
    "analyses": "docs/analyses.md",
    "copilote": "docs/copilote-ia.md",
    "tableau-de-bord": "docs/tableau-de-bord.md",
    "exploitation": "docs/exploitation.md",
    "autonomie": "docs/autonomie.md",
    "securite": "docs/securite.md",
    "donnees-ouvertes": "docs/donnees-ouvertes.md",
}
#: Une decision se lit d'un bloc : son contexte et sa justification ensemble.
DECISIONS = "docs/adr"


@dataclass(frozen=True)
class Section:
    titre: str
    fichier: str
    texte: str


def _identifiant(titre: str) -> str:
    sans_accents = unicodedata.normalize("NFKD", titre).encode("ascii", "ignore").decode()
    mots = re.sub(r"[^a-z0-9]+", "-", sans_accents.lower()).strip("-")
    return re.sub(r"^\d+-", "", mots)[:60].rstrip("-")


def _nettoyer(texte: str, fichier: str) -> str:
    """Sans images, et avec des liens que le visiteur peut ouvrir."""
    texte = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)|!\[[^\]]*\]\([^)]*\)", "", texte)
    texte = re.sub(r"(?m)^\[Retour au README\].*$", "", texte)

    def absolu(lien: re.Match) -> str:
        cible = lien.group(1)
        if cible.startswith("#"):
            return f"]({DEPOT}{fichier}{cible})"
        return f"]({DEPOT}{posixpath.normpath(posixpath.join(posixpath.dirname(fichier), cible))})"

    return re.sub(r"\]\((?!https?://)([^)\s]+)\)", absolu, texte).strip()


def lire(racine: Path) -> dict[str, Section]:
    """{identifiant: section}, dans l'ordre des documents. Vide sans `docs/`."""
    sections: dict[str, Section] = {}
    for page, fichier in PAGES.items():
        chemin = racine / fichier
        if not chemin.exists():
            continue
        contenu = chemin.read_text(encoding="utf-8")
        # Le preambule (avant le premier `##`) n'est que le titre de la page,
        # sauf dans le README ou il presente le projet.
        morceaux = re.split(r"(?m)^## ", contenu)
        if page == "presentation":
            sections[page] = Section("SkyTrace", fichier, _nettoyer(morceaux[0], fichier))
        for morceau in morceaux[1:]:
            titre = morceau.splitlines()[0].strip()
            sections[f"{page}/{_identifiant(titre)}"] = Section(
                titre, fichier, _nettoyer("## " + morceau, fichier)
            )
    for chemin in sorted((racine / DECISIONS).glob("*.md")):
        fichier = f"{DECISIONS}/{chemin.name}"
        contenu = chemin.read_text(encoding="utf-8")
        titre = re.sub(r"^#\s*(ADR \d+ - )?", "", contenu.splitlines()[0]).strip()
        sections[f"decision/{_identifiant(titre)}"] = Section(
            titre, fichier, _nettoyer(contenu, fichier)
        )
    return sections
