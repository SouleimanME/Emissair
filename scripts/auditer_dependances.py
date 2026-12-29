"""Audite les dependances installees, avec des exceptions qui expirent seules.

POURQUOI. pip-audit fait rougir la CI des qu'une faille est publiee, et c'est
voulu. Mais une faille sans correctif ne se corrige pas en mettant a jour : la
CI resterait rouge pour rien, et une CI toujours rouge n'alerte plus personne.

Une exception n'est donc admise que si :
  * elle vise une faille precise (identifiant ou alias) d'un paquet precis ;
  * son motif dit pourquoi le projet n'est pas expose ;
  * aucune version corrigee n'existe. Des qu'un correctif parait, la faille
    refait echouer la CI, et la mise a jour hebdomadaire l'installe.

Toute autre faille, sur n'importe quel paquet, fait echouer la CI.

Usage :
    python scripts/auditer_dependances.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field

#: Faille -> (paquet, motif). A retirer des que la faille disparait.
EXCEPTIONS: dict[str, tuple[str, str]] = {
    "GHSA-rr9w-vmjp-9cg9": (
        "pillow",
        "plantage d'ImageMath sur un TIFF piege ; le projet n'appelle jamais "
        "ImageMath et ne lit aucune image envoyee par un visiteur",
    ),
}


@dataclass
class Verdict:
    tolerees: list[str] = field(default_factory=list)
    problemes: list[str] = field(default_factory=list)
    obsoletes: list[str] = field(default_factory=list)


def examiner(rapport: dict, exceptions: dict[str, tuple[str, str]]) -> Verdict:
    """Classe les failles du rapport JSON de pip-audit."""
    verdict, vues = Verdict(), set()
    for dependance in rapport.get("dependencies", []):
        paquet = dependance["name"].lower()
        version = dependance.get("version", "?")
        for faille in dependance.get("vulns", []):
            noms = [faille["id"], *faille.get("aliases", [])]
            cle = next((n for n in noms if n in exceptions), None)
            nom = f"{paquet} {version} : {faille['id']}"
            correctifs = faille.get("fix_versions") or []
            if cle is None or exceptions[cle][0] != paquet:
                suite = f"corrigee en {', '.join(correctifs)}" if correctifs else "sans correctif"
                verdict.problemes.append(f"{nom}, {suite}")
            elif correctifs:
                vues.add(cle)
                verdict.problemes.append(
                    f"{nom} : un correctif existe ({', '.join(correctifs)}), "
                    f"l'exception {cle} ne tient plus"
                )
            else:
                vues.add(cle)
                verdict.tolerees.append(f"{nom}, toleree : {exceptions[cle][1]}")
    # pip-audit peut citer deux fois la meme faille.
    verdict.tolerees = list(dict.fromkeys(verdict.tolerees))
    verdict.problemes = list(dict.fromkeys(verdict.problemes))
    verdict.obsoletes = sorted(set(exceptions) - vues)
    return verdict


def main() -> int:
    sortie = subprocess.run(
        [sys.executable, "-m", "pip_audit", "-f", "json", "--progress-spinner", "off"],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        rapport = json.loads(sortie.stdout)
    except json.JSONDecodeError:
        print(sortie.stderr, file=sys.stderr)
        print("pip-audit n'a pas rendu de rapport.", file=sys.stderr)
        return 1
    verdict = examiner(rapport, EXCEPTIONS)
    for ligne in verdict.tolerees:
        print(ligne)
    for cle in verdict.obsoletes:
        print(f"::warning::L'exception {cle} ne sert plus : la retirer.")
    for ligne in verdict.problemes:
        print(f"::error::{ligne}")
    if verdict.problemes:
        return 1
    print(f"{len(rapport.get('dependencies', []))} dependances auditees, aucune faille bloquante.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
