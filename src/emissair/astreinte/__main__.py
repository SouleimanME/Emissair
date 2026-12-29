"""`python -m emissair.astreinte diagnostiquer | retablir --execution N`.

Lancé par `.github/workflows/astreinte.yml` à la fin de chaque collecte :
`diagnostiquer` après un échec, `retablir` après un succès. Le dépôt vient de
`GITHUB_REPOSITORY`, le jeton de `GITHUB_TOKEN`.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from emissair.astreinte import rapport
from emissair.astreinte.dossier import constituer, instant
from emissair.astreinte.github import GitHub

#: Enquêtes par jour, au plus. Au-delà, l'issue paraît avec le seul dossier.
ENQUETES_PAR_JOUR = 3


def _github() -> GitHub:
    depot = os.environ.get("GITHUB_REPOSITORY", "")
    return GitHub(depot, os.environ.get("GITHUB_TOKEN", ""))


def _enqueter(dossier, depot_local: Path):
    """Le diagnostic, ou rien et la raison."""
    from emissair.astreinte.enquete import EnqueteError, Enqueteur

    enqueteur = Enqueteur(dossier, depot_local)
    try:
        diagnostic = enqueteur.enqueter()
    except EnqueteError as exc:
        return None, str(exc), enqueteur
    except Exception as exc:  # noqa: BLE001 - l'issue doit paraître quand même
        return None, f"enquête interrompue ({type(exc).__name__})", enqueteur
    return diagnostic, "", enqueteur


def diagnostiquer(args: argparse.Namespace) -> int:
    gh = _github()
    dossier = constituer(gh, args.execution)
    if not dossier.travail:
        print("Aucun job en échec dans cette exécution : rien à faire.")
        return 0

    if not args.sec:
        for issue in gh.issues(rapport.ETIQUETTE):
            if (rapport.lire_marque(issue.get("body")) or {}).get("signature") == dossier.signature:
                gh.commenter(issue["number"], rapport.recidive(dossier))
                print(f"Même panne que l'issue {issue['number']} : commentaire ajouté.")
                return 0

    note = ""
    diagnostic = None
    if args.sans_modele:
        note = "enquête désactivée pour ce passage."
    elif not args.sec and _enquetes_du_jour(gh) >= ENQUETES_PAR_JOUR:
        note = f"plafond de {ENQUETES_PAR_JOUR} enquêtes par jour atteint."
    else:
        diagnostic, note, enqueteur = _enqueter(dossier, Path(args.depot_local))
        cout = enqueteur.usage.cost_usd(enqueteur.modele)
        print(f"Enquête : {'conclue' if diagnostic else note} ({cout or 0:.3f} $)")

    titre, corps = rapport.rediger(dossier, diagnostic, note)
    if args.sec:
        print(titre, corps, sep="\n\n")
        return 0
    gh.creer_etiquette(rapport.ETIQUETTE, "b60d4f", "Échecs de la collecte, diagnostiqués")
    issue = gh.creer_issue(titre, corps, [rapport.ETIQUETTE])
    print(f"Issue ouverte : {issue.get('html_url')}")
    if dossier.retabli:
        gh.commenter(issue["number"], rapport.retabli(dossier.date, dossier.retabli))
        gh.fermer(issue["number"])
    return 0


def _enquetes_du_jour(gh: GitHub) -> int:
    depuis = datetime.now(UTC) - timedelta(days=1)
    return sum(
        1
        for issue in gh.issues(rapport.ETIQUETTE, etat="all", nombre=20)
        if (instant(issue.get("created_at")) or depuis) > depuis
        and "Pas de diagnostic automatique" not in (issue.get("body") or "")
    )


def retablir(args: argparse.Namespace) -> int:
    gh = _github()
    run = gh.execution(args.execution)
    fin = instant(run.get("created_at"))
    if run.get("conclusion") != "success" or fin is None:
        return 0
    succes = {"date": fin, "lien": str(run.get("html_url", ""))}
    for issue in gh.issues(rapport.ETIQUETTE):
        debut = instant((rapport.lire_marque(issue.get("body")) or {}).get("debut"))
        if debut is not None and debut < fin:
            gh.commenter(issue["number"], rapport.retabli(debut, succes))
            gh.fermer(issue["number"])
            print(f"Issue {issue['number']} fermée.")
    return 0


def main(argv: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(prog="python -m emissair.astreinte")
    commandes = analyseur.add_subparsers(dest="commande", required=True)

    d = commandes.add_parser("diagnostiquer", help="Enquête sur une exécution en échec.")
    d.add_argument("--execution", type=int, required=True)
    d.add_argument("--depot-local", default=".", help="Clone du dépôt, historique complet.")
    d.add_argument("--sec", action="store_true", help="Affiche l'issue sans rien publier.")
    d.add_argument("--sans-modele", action="store_true", help="Le dossier seul, sans Claude.")
    d.set_defaults(handler=diagnostiquer)

    r = commandes.add_parser("retablir", help="Ferme les issues d'avant une collecte réussie.")
    r.add_argument("--execution", type=int, required=True)
    r.set_defaults(handler=retablir)

    args = analyseur.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
