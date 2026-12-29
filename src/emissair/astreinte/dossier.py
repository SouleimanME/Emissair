"""Le dossier d'un échec : tout ce qui s'établit sans modèle.

L'étape fautive, son journal, les erreurs que GitHub a relevées, la série en
cours (premier échec ou sixième d'affilée), les commits arrivés depuis le
dernier succès, et un éventuel succès postérieur. C'est ce que lit l'agent en
premier, et ce que montre l'issue quand il n'y a pas d'agent.

Le journal passe par `caviarder` avant tout usage. GitHub masque déjà les
secrets déclarés ; on retire en plus ce qui ressemble à une clé, un jeton,
une adresse signée ou un courriel, parce que l'issue est publique.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from emissair.astreinte.github import GitHub

#: Conclusions qui valent un échec ; `cancelled` et `skipped` n'en sont pas.
ECHECS = {"failure", "timed_out"}
#: Lignes de l'étape fautive montrées d'emblée : le début, puis la fin.
TETE, QUEUE = 20, 180
LIGNE_MAX = 500

_HORODATAGE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?Z ?")
_SECRETS = [
    re.compile(
        r"sk-ant-[\w-]{8,}|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_\w{16,}"
        r"|AKIA[0-9A-Z]{16}|xox[abprs]-[\w-]{8,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]+"
    ),
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
]
_CLE_VALEUR = re.compile(
    r"(?i)\b(authorization|bearer|token|password|passwd|secret|api[_-]?key|access[_-]?key)"
    r"(\s*[:=]\s*|\s+)([^\s,;]{8,})"
)
_ADRESSE = re.compile(r"https?://[^\s'\"<>)\]]+")
_EXCEPTION = re.compile(r"(Error|Exception|Erreur|Timeout|Killed|Out of Memory)\b", re.I)


def caviarder(texte: str) -> str:
    """Retire d'une ligne de journal ce qui ne doit pas paraître dans une issue publique."""
    texte = _ADRESSE.sub(lambda m: _sans_requete(m[0]), texte)
    for motif in _SECRETS:
        texte = motif.sub("[caviardé]", texte)
    texte = _CLE_VALEUR.sub(lambda m: f"{m[1]}{m[2]}[caviardé]", texte)
    return texte[:LIGNE_MAX]


def _sans_requete(adresse: str) -> str:
    """L'adresse sans identifiants ni paramètres : une adresse signée vit dans sa requête."""
    try:
        morceaux = urlsplit(adresse)
    except ValueError:
        return "[adresse]"
    if not morceaux.hostname:
        return "[adresse]"
    return f"{morceaux.scheme}://{morceaux.hostname}{morceaux.path}"


def instant(valeur: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(valeur).replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass
class Dossier:
    depot: str
    numero: int
    lien: str
    evenement: str
    date: datetime
    sha: str
    tentative: int
    workflow: str
    travail: str = ""
    etape: str = ""
    numero_etape: int | None = None
    etapes: list[tuple[int, str, str]] = field(default_factory=list)
    erreurs: list[str] = field(default_factory=list)
    journal: list[str] = field(default_factory=list)
    extrait: tuple[int, int] = (0, 0)  # lignes [début, fin) du journal
    echecs_consecutifs: int = 1
    dernier_succes: dict | None = None
    retabli: dict | None = None
    commits: list[dict] = field(default_factory=list)
    fichiers: list[str] = field(default_factory=list)
    lacunes: list[str] = field(default_factory=list)

    @property
    def signature(self) -> str:
        """Ce qui distingue une panne d'une autre : l'étape et sa dernière erreur, chiffres ôtés."""
        debut, fin = self.extrait
        motif = ""
        for ligne in reversed(self.journal[debut:fin]):
            if _EXCEPTION.search(ligne) and "Process completed with exit code" not in ligne:
                motif = ligne
                break
        motif = re.sub(r"[0-9a-f]{7,}|\d+", "0", motif.lower())
        motif = re.sub(r"\s+", " ", motif).strip()
        cle = f"{self.workflow}|{self.travail}|{self.etape}|{motif}"
        return hashlib.sha1(cle.encode()).hexdigest()[:12]  # noqa: S324 - empreinte, pas sécurité

    def lignes(self, debut: int, fin: int) -> str:
        """Les lignes [debut, fin) du journal, chacune précédée de son numéro (à partir de 1)."""
        return "\n".join(f"{n + 1}| {self.journal[n]}" for n in range(debut, fin))

    def extrait_texte(self) -> str:
        debut, fin = self.extrait
        if fin - debut <= TETE + QUEUE:
            return self.lignes(debut, fin)
        return (
            self.lignes(debut, debut + TETE)
            + f"\n[… {fin - debut - TETE - QUEUE} lignes, lisibles avec lire_journal …]\n"
            + self.lignes(fin - QUEUE, fin)
        )

    def texte(self) -> str:
        """Le dossier tel que le lit l'agent."""
        quand = self.date.strftime("%Y-%m-%d %H:%M UTC")
        parties = [
            f"# Échec du workflow « {self.workflow} »",
            f"Dépôt {self.depot}. Exécution {self.numero} ({self.evenement}, tentative "
            f"{self.tentative}), le {quand}, commit {self.sha[:7]}.",
            f"Job « {self.travail} », étape {self.numero_etape} « {self.etape} » en échec.",
        ]
        if self.etapes:
            parties.append(
                "Étapes : " + " ; ".join(f"{n} {nom} ({etat})" for n, nom, etat in self.etapes)
            )
        serie = f"{self.echecs_consecutifs}e échec d'affilée."
        if self.dernier_succes:
            serie += (
                f" Dernier succès : exécution {self.dernier_succes['numero']}, le "
                f"{self.dernier_succes['date']:%Y-%m-%d %H:%M} UTC, commit "
                f"{self.dernier_succes['sha'][:7]}."
            )
        parties.append(serie)
        if self.retabli:
            parties.append(
                f"Une exécution postérieure a réussi : {self.retabli['numero']}, le "
                f"{self.retabli['date']:%Y-%m-%d %H:%M} UTC."
            )
        if self.erreurs:
            parties.append(
                "Erreurs relevées par GitHub :\n" + "\n".join(f"- {e}" for e in self.erreurs)
            )
        if self.commits:
            parties.append(
                "Commits depuis le dernier succès :\n"
                + "\n".join(f"- {c['sha'][:7]} {c['sujet']}" for c in self.commits)
            )
            if self.fichiers:
                parties.append("Fichiers modifiés : " + ", ".join(self.fichiers))
        elif self.dernier_succes:
            parties.append("Aucun commit depuis le dernier succès : le code n'a pas changé.")
        parties.extend(f"Non disponible : {lacune}." for lacune in self.lacunes)
        debut, fin = self.extrait
        parties.append(
            f"Journal de l'étape, lignes {debut + 1} à {fin} sur {len(self.journal)} "
            "(début ↦ <journal>, fin ↦ </journal>) :\n<journal>\n"
            + self.extrait_texte()
            + "\n</journal>"
        )
        return "\n\n".join(parties)


def _decouper(
    brut: str, debut: datetime | None, fin: datetime | None
) -> tuple[list[str], int, int]:
    """Le journal sans horodatage, et les lignes [i, j) écrites pendant l'étape."""
    lignes, dans = [], []
    for n, ligne in enumerate(brut.splitlines()):
        m = _HORODATAGE.match(ligne)
        moment = instant(m[1] + "+00:00") if m else None
        lignes.append(caviarder(ligne[m.end() :] if m else ligne))
        if moment and debut and fin and debut <= moment <= fin:
            dans.append(n)
    if dans:
        # Le nettoyage du job tombe dans la même seconde que la fin de l'étape.
        debut_etape, fin_etape = dans[0], dans[-1] + 1
        for n in range(debut_etape + 1, fin_etape):
            if lignes[n].startswith(("Post job cleanup.", "##[group]Run ")):
                return lignes, debut_etape, n
        return lignes, debut_etape, fin_etape
    return lignes, max(0, len(lignes) - (TETE + QUEUE)), len(lignes)


def constituer(gh: GitHub, numero: int) -> Dossier:
    """Le dossier de l'exécution `numero`, lu sur GitHub."""
    run = gh.execution(numero)
    dossier = Dossier(
        depot=gh.depot,
        numero=int(run["id"]),
        lien=str(run.get("html_url", "")),
        evenement=str(run.get("event", "")),
        date=instant(run.get("created_at")) or datetime.now(UTC),
        sha=str(run.get("head_sha", "")),
        tentative=int(run.get("run_attempt") or 1),
        workflow=str(run.get("name", "")),
    )

    travaux = gh.travaux(numero)
    fautif = next((t for t in travaux if t.get("conclusion") in ECHECS), None)
    if fautif is None:
        dossier.lacunes.append("aucun job en échec dans cette exécution")
    else:
        dossier.travail = str(fautif.get("name", ""))
        etapes = [e for e in fautif.get("steps", []) if e.get("number", 0) < 20]
        dossier.etapes = [(e["number"], e["name"], e.get("conclusion") or "?") for e in etapes]
        etape = next((e for e in etapes if e.get("conclusion") in ECHECS), None)
        if etape:
            dossier.etape, dossier.numero_etape = etape["name"], etape["number"]
        try:
            brut = gh.journal(int(fautif["id"]))
        except Exception as exc:  # noqa: BLE001 - le reste du dossier vaut quand même
            dossier.lacunes.append(f"journal du job ({type(exc).__name__})")
        else:
            debut = instant(etape.get("started_at")) if etape else None
            fin = instant(etape.get("completed_at")) if etape else None
            if fin:
                fin = fin.replace(microsecond=999_999)
            dossier.journal, i, j = _decouper(brut, debut, fin)
            dossier.extrait = (i, j)
            dossier.erreurs = [
                ligne.split("##[error]", 1)[1].strip()
                for ligne in dossier.journal
                if "##[error]" in ligne
            ][:10]

    _situer(gh, dossier, run)
    return dossier


def _situer(gh: GitHub, dossier: Dossier, run: dict) -> None:
    """La série d'échecs, le dernier succès, un succès postérieur et les commits entre-temps."""
    try:
        recentes = gh.executions(int(run["workflow_id"]), autour=dossier.date)
    except Exception as exc:  # noqa: BLE001
        dossier.lacunes.append(f"historique des exécutions ({type(exc).__name__})")
        return

    def resume(r: dict) -> dict:
        return {
            "numero": int(r["id"]),
            "date": instant(r.get("created_at")) or dossier.date,
            "sha": str(r.get("head_sha", "")),
            "lien": str(r.get("html_url", "")),
        }

    avant = [r for r in recentes if (instant(r.get("created_at")) or dossier.date) < dossier.date]
    apres = [r for r in recentes if (instant(r.get("created_at")) or dossier.date) > dossier.date]
    for r in avant:  # du plus récent au plus ancien
        if r.get("conclusion") == "success":
            dossier.dernier_succes = resume(r)
            break
        if r.get("conclusion") in ECHECS:
            dossier.echecs_consecutifs += 1
    succes = [r for r in apres if r.get("conclusion") == "success"]
    if succes:
        dossier.retabli = resume(succes[-1])

    base = (dossier.dernier_succes or {}).get("sha", "")
    if base and dossier.sha and base != dossier.sha:
        try:
            comparaison = gh.comparer(base, dossier.sha)
        except Exception as exc:  # noqa: BLE001
            dossier.lacunes.append(f"commits depuis le dernier succès ({type(exc).__name__})")
            return
        dossier.commits = [
            {
                "sha": str(c["sha"]),
                "sujet": caviarder(str(c["commit"]["message"]).splitlines()[0])[:150],
            }
            for c in comparaison.get("commits", [])[-20:]
        ]
        dossier.fichiers = [str(f["filename"]) for f in comparaison.get("files", [])[:40]]
