"""L'issue : le diagnostic mis en page, assaini, avec sa marque pour la suite.

Le texte du modèle paraît dans une issue publique. Avant publication : pas
de mention `@` (elle notifierait quelqu'un), pas de HTML, pas d'image, et un
lien n'est cliquable que s'il mène au dépôt lui-même. Les extraits, déjà
vérifiés, restent tels quels dans des blocs de code, où rien ne s'interprète.

La marque, un commentaire HTML invisible en fin d'issue, garde la signature
de la panne et sa date : un nouvel échec de même signature devient un
commentaire, et la première collecte réussie ferme l'issue.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from emissair.astreinte.dossier import Dossier
from emissair.edition import MOIS, nom_du_modele

ETIQUETTE = "astreinte"
NOMS = {"Collecte planifiee": "Collecte"}
_MARQUE = re.compile(r"<!-- astreinte (\{.*?\}) -->", re.S)


def quand(instant: datetime) -> str:
    """« 12 décembre à 20 h 43 UTC »."""
    return f"{instant.day} {MOIS[instant.month - 1]} à {instant.hour} h {instant.minute:02d} UTC"


def duree(secondes: float) -> str:
    """« 2 h 05 », « 40 min »."""
    minutes = max(1, round(secondes / 60))
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d}"


def assainir(texte: str, depot: str) -> str:
    """Le texte du modèle, sans rien qui notifie, s'exécute ou mène ailleurs que le dépôt."""
    permis = f"https://github.com/{depot}/"
    texte = texte.replace("<", "&lt;").replace("![", "[")
    texte = re.sub(r"@(?=[\w-])", "@\u200b", texte)
    texte = re.sub(
        r"\[([^\]]*)\]\(([^)]*)\)",
        lambda m: m[0] if m[2].startswith(permis) else m[1],
        texte,
    )

    def adresse(m: re.Match) -> str:
        nue = m[0].rstrip(".,;:!?")
        reste = m[0][len(nue) :]
        return (nue if nue.startswith(permis) else f"`{nue}`") + reste

    return re.sub(r"(?<![(`])https?://[^\s)`]+", adresse, texte)


def bloc(texte: str) -> str:
    """Un bloc de code qui ne peut pas être refermé par son contenu."""
    return "````text\n" + re.sub(r"`{3,}", "ʼʼʼ", texte.strip("\n")) + "\n````"


def marque(dossier: Dossier, diagnostic: Any = None) -> str:
    donnees = {
        "signature": dossier.signature,
        "execution": dossier.numero,
        "debut": dossier.date.isoformat(),
        "categorie": getattr(diagnostic, "categorie", None),
        "confiance": getattr(diagnostic, "confiance", None),
    }
    return "<!-- astreinte " + json.dumps(donnees).replace("--", "- -") + " -->"


def lire_marque(corps: str | None) -> dict[str, Any] | None:
    m = _MARQUE.search(corps or "")
    if m is None:
        return None
    try:
        donnees = json.loads(m[1])
    except ValueError:
        return None
    return donnees if isinstance(donnees, dict) else None


def _contexte(dossier: Dossier) -> list[str]:
    lignes = [
        f"**Étape en échec** : « {dossier.etape or 'inconnue'} » du job « {dossier.travail} », "
        f"[exécution du {quand(dossier.date)}]({dossier.lien}), commit `{dossier.sha[:7]}`.",
    ]
    serie = (
        "Premier échec"
        if dossier.echecs_consecutifs == 1
        else f"{dossier.echecs_consecutifs}e échec d'affilée"
    )
    if dossier.dernier_succes:
        serie += f" ; dernier succès le {quand(dossier.dernier_succes['date'])}"
        serie += (
            f", {len(dossier.commits)} commit{'s' if len(dossier.commits) > 1 else ''} depuis"
            if dossier.commits
            else ", sans commit depuis"
        )
    lignes.append(f"**Historique** : {serie}.")
    return lignes


def _journal(dossier: Dossier, nombre: int = 40) -> list[str]:
    debut, fin = dossier.extrait
    if fin <= debut:
        return []
    depart = max(debut, fin - nombre)
    return [
        f"<details><summary>Journal de l'étape, lignes {depart + 1} à {fin}</summary>\n",
        bloc(dossier.lignes(depart, fin)),
        "\n</details>",
    ]


def _diagnostic(diagnostic: Any, depot: str) -> list[str]:
    passager = (
        "Oui : elle devrait passer seule, la prochaine collecte le dira."
        if diagnostic.passager
        else "Non : elle demande une correction."
    )
    parties = [
        "## Diagnostic",
        f"**Cause probable** (confiance {diagnostic.confiance}, {diagnostic.categorie}) : "
        f"{assainir(diagnostic.resume, depot)}",
        f"**Panne passagère ?** {passager}",
    ]
    if diagnostic.preuves:
        parties.append("## Preuves")
        parties += [
            f"{p['source'].capitalize()}, {assainir(p['reference'], depot)} :\n\n{bloc(p['extrait'])}"
            for p in diagnostic.preuves
        ]
    if diagnostic.correction:
        parties += ["## Correction proposée", assainir(diagnostic.correction, depot)]
    if diagnostic.non_verifie:
        parties += ["## Non vérifié", assainir(diagnostic.non_verifie, depot)]
    return parties


def _signature(diagnostic: Any, code: str) -> str:
    if diagnostic is None:
        return f"<sub>Ouverte par l'[agent d'astreinte]({code}).</sub>"
    cout = f"{diagnostic.cout_usd:.2f} $".replace(".", ",") if diagnostic.cout_usd else "?"
    verif = (
        "Chaque extrait cité a été retrouvé mot pour mot dans le journal, le code ou les commits"
    )
    if diagnostic.ecartees:
        s = "s" if diagnostic.ecartees > 1 else ""
        verif += f" ; {diagnostic.ecartees} citation{s} introuvable{s} retirée{s}"
    etapes = f"{diagnostic.etapes} étape{'s' if diagnostic.etapes > 1 else ''}"
    return (
        f"<sub>Diagnostic de l'[agent d'astreinte]({code}) ({nom_du_modele(diagnostic.modele)}), "
        f"en {etapes}, pour {cout}. {verif}. Il peut se tromper : les preuves sont là pour "
        "le vérifier.</sub>"
    )


def rediger(dossier: Dossier, diagnostic: Any = None, note: str = "") -> tuple[str, str]:
    """Le titre et le corps de l'issue."""
    nom = NOMS.get(dossier.workflow, dossier.workflow)
    depot = dossier.depot
    parties = _contexte(dossier)
    if diagnostic is None:
        titre = f"{nom} en échec à l'étape « {dossier.etape or 'inconnue'} »"
        if dossier.erreurs:
            parties.append(
                "**Erreurs relevées par GitHub** :\n"
                + "\n".join(f"- `{e.replace('`', 'ʼ')}`" for e in dossier.erreurs[:5])
            )
        if note:
            parties.append(f"Pas de diagnostic automatique : {note}")
    else:
        titre = f"{nom} en échec : {assainir(diagnostic.titre, depot)}"
        parties += _diagnostic(diagnostic, depot)
    parties += _journal(dossier)
    code = f"https://github.com/{depot}/tree/main/src/emissair/astreinte"
    parties += ["---", _signature(diagnostic, code), marque(dossier, diagnostic)]
    return titre[:120], "\n\n".join(parties)


def recidive(dossier: Dossier) -> str:
    return (
        f"Nouvel échec de même signature le {quand(dossier.date)} "
        f"([exécution]({dossier.lien})), {dossier.echecs_consecutifs}e d'affilée. "
        "Pas de nouvelle enquête : la cause est sans doute la même."
    )


def retabli(depuis: datetime, succes: dict) -> str:
    ecart = (succes["date"] - depuis).total_seconds()
    return (
        f"Rétabli : la collecte du {quand(succes['date'])} a réussi "
        f"([exécution]({succes['lien']})). Incident de {duree(ecart)}."
    )
