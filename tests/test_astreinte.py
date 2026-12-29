"""L'agent d'astreinte, sans réseau ni clé : un faux GitHub et un faux Claude.

On vérifie ce qui rend l'issue digne de confiance : le journal caviardé, la
série d'échecs bien comptée, le jeton jamais envoyé hors de GitHub, les
citations introuvables retirées, le texte du modèle assaini, une panne qui
dure ne coûtant qu'une enquête, et l'issue fermée au retour du succès.
"""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from emissair.astreinte import __main__ as astreinte
from emissair.astreinte import rapport
from emissair.astreinte.dossier import caviarder, constituer
from emissair.astreinte.enquete import CONCLURE, ETAPES_MAX, EnqueteError, Enqueteur
from emissair.astreinte.github import GitHub

DEPOT = "proprio/emissair"
RACINE = Path(__file__).resolve().parents[1]

JOURNAL = "\n".join(
    [
        "2026-12-12T20:47:50.1000000Z ##[group]Run emissair prevoir",
        "2026-12-12T20:47:52.0000000Z prevision ecrite",
        "2026-12-12T20:47:53.2000000Z ##[group]Run emissair publier-entrepot",
        "2026-12-12T20:48:10.0000000Z Traceback (most recent call last):",
        '2026-12-12T20:48:10.1000000Z   File "service.py", line 288, in publier',
        "2026-12-12T20:48:10.2000000Z duckdb.IOException: IO Error: No space left on device (42 Go)",
        "2026-12-12T20:48:11.0000000Z envoi vers https://compte.r2.example.com/lac?X-Amz-Signature=abc123",
        "2026-12-12T20:48:35.0000000Z ##[error]Process completed with exit code 1.",
        "2026-12-12T20:48:35.1000000Z Post job cleanup.",
        "2026-12-12T20:48:35.2000000Z [command]/usr/bin/git config --local --unset-all x",
    ]
)


def run(numero, conclusion, heure, sha="a" * 40):
    return {
        "id": numero,
        "name": "Collecte planifiee",
        "conclusion": conclusion,
        "created_at": f"2026-12-12T{heure}:43:08Z",
        "head_sha": sha,
        "html_url": f"https://github.com/{DEPOT}/actions/runs/{numero}",
        "event": "schedule",
        "run_attempt": 1,
        "workflow_id": 7,
    }


class FauxGitHub:
    """Rejoue l'API : chaque requête trouve sa réponse par le début de son chemin."""

    def __init__(self, issues=None):
        self.appels: list[tuple[str, str, dict, dict | None]] = []
        self.issues = issues or []
        self.runs = [
            run(6, "success", "22", sha="b" * 40),
            run(5, "failure", "20", sha="c" * 40),
            run(4, "failure", "19"),
            run(3, "cancelled", "18"),
            run(2, "success", "17"),
        ]

    def __call__(self, methode, adresse, entetes, corps):
        donnees = json.loads(corps) if corps else None
        self.appels.append((methode, adresse, entetes, donnees))
        chemin = adresse.removeprefix(f"https://api.github.com/repos/{DEPOT}/")
        if adresse.startswith("https://stockage.example.net/"):
            return 200, {}, JOURNAL.encode()
        if chemin.startswith("actions/jobs/"):
            return 302, {"Location": "https://stockage.example.net/journal?sig=x"}, b""
        if chemin.startswith("actions/runs/5/jobs"):
            etapes = [
                {"number": 10, "name": "Prevision", "conclusion": "success"},
                {
                    "number": 11,
                    "name": "Publication de l'entrepot de service",
                    "conclusion": "failure",
                    "started_at": "2026-12-12T20:47:53Z",
                    "completed_at": "2026-12-12T20:48:35Z",
                },
            ]
            travaux = [{"id": 99, "name": "collect", "conclusion": "failure", "steps": etapes}]
            return 200, {}, json.dumps({"jobs": travaux}).encode()
        if chemin.startswith("actions/runs/"):
            numero = int(chemin.split("/")[2])
            return 200, {}, json.dumps(next(r for r in self.runs if r["id"] == numero)).encode()
        if chemin.startswith("actions/workflows/7/runs"):
            return 200, {}, json.dumps({"workflow_runs": self.runs}).encode()
        if chemin.startswith("compare/"):
            commits = [
                {"sha": "c" * 40, "commit": {"message": "perf: un entrepot plus gros\n\ncorps"}}
            ]
            fichiers = [{"filename": "src/emissair/warehouse/service.py"}]
            return 200, {}, json.dumps({"commits": commits, "files": fichiers}).encode()
        if chemin.startswith("issues?"):
            return 200, {}, json.dumps(self.issues).encode()
        if methode == "POST" and chemin == "issues":
            return 201, {}, json.dumps({"number": 12, "html_url": "https://x/12"}).encode()
        return 201, {}, b"{}"

    def ecrits(self, methode=None):
        return [(m, a, d) for m, a, _, d in self.appels if m != "GET" and m == (methode or m)]


@pytest.fixture
def faux():
    return FauxGitHub()


@pytest.fixture
def dossier(faux):
    return constituer(GitHub(DEPOT, "jeton-secret", transport=faux), 5)


# ---------------------------------------------------------------------------
# Le dossier
# ---------------------------------------------------------------------------
def test_caviarder_retire_cles_courriels_et_adresses_signees():
    ligne = (
        # Assemblés ici : aucun détecteur de secrets ne doit prendre le test pour une fuite.
        "cle " + "sk-ant-" + "api03-abcdefghij token=" + "ghp_" + "abcdefghijklmnopqrstuv "
        "par moi@exemple.fr sur https://user:mdp@hote.net/chemin?sig=zzz"
    )
    propre = caviarder(ligne)
    for fuite in ("sk-ant", "ghp_", "moi@", "mdp", "sig=zzz"):
        assert fuite not in propre
    assert "https://hote.net/chemin" in propre


def test_le_dossier_isole_l_etape_et_compte_la_serie(dossier):
    assert dossier.etape == "Publication de l'entrepot de service"
    debut, fin = dossier.extrait
    extrait = dossier.journal[debut:fin]
    assert extrait[0].startswith("##[group]Run emissair publier-entrepot")
    assert "prevision ecrite" not in extrait
    # Le nettoyage du job, dans la même seconde, n'est pas l'étape.
    assert extrait[-1] == "##[error]Process completed with exit code 1."
    assert dossier.erreurs == ["Process completed with exit code 1."]
    # 5 et 4 en échec, 3 annulée (ne compte pas), 2 réussie.
    assert dossier.echecs_consecutifs == 2
    assert dossier.dernier_succes["numero"] == 2
    assert dossier.retabli["numero"] == 6
    assert dossier.commits[0]["sujet"] == "perf: un entrepot plus gros"
    assert "X-Amz-Signature" not in "\n".join(dossier.journal)


def test_le_jeton_ne_suit_pas_la_redirection_du_journal(faux, dossier):
    vers_stockage = [e for _, a, e, _ in faux.appels if a.startswith("https://stockage")]
    assert vers_stockage and all("Authorization" not in e for e in vers_stockage)
    vers_github = [e for _, a, e, _ in faux.appels if a.startswith("https://api.github.com")]
    assert all(e["Authorization"] == "Bearer jeton-secret" for e in vers_github)


def test_la_signature_ignore_les_chiffres(dossier):
    autre = constituer(GitHub(DEPOT, transport=FauxGitHub()), 5)
    autre.journal = [ligne.replace("42", "17") for ligne in autre.journal]
    assert autre.signature == dossier.signature
    autre.journal = [ligne.replace("No space", "Permission denied") for ligne in autre.journal]
    assert autre.signature != dossier.signature


def test_un_depot_invalide_est_refuse():
    with pytest.raises(ValueError):
        GitHub("proprio/emissair/../autre")


# ---------------------------------------------------------------------------
# L'issue
# ---------------------------------------------------------------------------
def test_assainir_ne_laisse_ni_mention_ni_lien_etranger():
    texte = rapport.assainir(
        "Voir @proprio, [ici](https://piege.example/x), https://piege.example/y, "
        f"[le code](https://github.com/{DEPOT}/blob/main/a.py) <img src=x> ![i](https://x)",
        DEPOT,
    )
    assert "@proprio" not in texte and "@\u200bproprio" in texte
    assert "(https://piege.example/x)" not in texte
    assert "`https://piege.example/y`" in texte
    assert f"[le code](https://github.com/{DEPOT}/blob/main/a.py)" in texte
    assert "<img" not in texte and "![" not in texte


def test_un_extrait_ne_peut_pas_refermer_son_bloc():
    assert rapport.bloc("a\n````\n# titre").count("````") == 2


def test_la_marque_se_relit(dossier):
    _, corps = rapport.rediger(dossier)
    assert rapport.lire_marque(corps)["signature"] == dossier.signature
    assert rapport.lire_marque("pas de marque") is None


def test_sans_diagnostic_l_issue_montre_le_dossier(dossier):
    titre, corps = rapport.rediger(dossier, note="pas de clé d'API.")
    assert titre == "Collecte en échec à l'étape « Publication de l'entrepot de service »"
    assert "2e échec d'affilée" in corps and "1 commit depuis" in corps
    assert "No space left on device" in corps
    assert "Pas de diagnostic automatique : pas de clé d'API." in corps


# ---------------------------------------------------------------------------
# L'enquête
# ---------------------------------------------------------------------------
def outil(identifiant, nom, **arguments):
    return SimpleNamespace(type="tool_use", id=identifiant, name=nom, input=arguments)


def message(*blocs, stop="tool_use", entree=20_000, sortie=1_000):
    usage = SimpleNamespace(
        input_tokens=entree,
        output_tokens=sortie,
        cache_creation_input_tokens=0,
        cache_read_input_tokens=0,
    )
    return SimpleNamespace(content=list(blocs), stop_reason=stop, usage=usage)


class FauxClaude:
    def __init__(self, *reponses):
        self.reponses = list(reponses)
        self.demandes: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._creer))

    def _creer(self, **parametres):
        # Une copie : la boucle complète ensuite la même liste de messages.
        self.demandes.append(copy.deepcopy(parametres))
        return self.reponses.pop(0)


def conclusion(*preuves, confiance="élevée"):
    return outil(
        "c",
        "conclure",
        titre="Disque du runner plein.",
        categorie="infrastructure",
        resume="L'entrepôt ne tient plus sur le disque.",
        confiance=confiance,
        preuves=[{"source": "journal", "reference": "ligne 6", "extrait": e} for e in preuves],
        correction="Élaguer avant d'écrire.",
        passager=False,
        non_verifie="",
    )


def test_une_citation_introuvable_est_retiree(dossier):
    client = FauxClaude(
        message(outil("o1", "chercher_journal", motif="no space")),
        message(
            conclusion(
                "duckdb.IOException: IO Error: No space left on device",
                "MemoryError: inventee de toutes pieces",
            )
        ),
    )
    diagnostic = Enqueteur(dossier, RACINE, client=client).enqueter()
    assert [p["extrait"] for p in diagnostic.preuves] == [
        "duckdb.IOException: IO Error: No space left on device"
    ]
    assert diagnostic.ecartees == 1
    assert diagnostic.confiance == "élevée"
    assert diagnostic.titre == "Disque du runner plein"
    resultat = client.demandes[1]["messages"][-1]["content"][0]
    assert resultat["type"] == "tool_result" and "1 ligne(s)" in resultat["content"]


def test_sans_preuve_verifiee_la_confiance_tombe(dossier):
    client = FauxClaude(message(conclusion("rien de tout cela n'a ete lu")))
    diagnostic = Enqueteur(dossier, RACINE, client=client).enqueter()
    assert diagnostic.preuves == [] and diagnostic.confiance == "faible"


def test_la_derniere_etape_ne_laisse_que_conclure(dossier):
    tours = [message(outil(f"o{n}", "lire_journal", debut=1, fin=3)) for n in range(ETAPES_MAX - 1)]
    client = FauxClaude(*tours, message(conclusion()))
    diagnostic = Enqueteur(dossier, RACINE, client=client).enqueter()
    assert diagnostic.etapes == ETAPES_MAX
    assert client.demandes[-1]["tools"] == [CONCLURE]
    assert len(client.demandes[0]["tools"]) > 1
    assert client.demandes[-1]["messages"][-1]["content"][-1]["type"] == "text"


def test_le_budget_coupe_l_enquete(dossier):
    # Plafond 0,40 $ : à 0,052 $ par tour chez Sonnet, les trois quarts (0,30 $)
    # sont passés après le sixième.
    tours = [
        message(outil(f"o{n}", "lire_journal", debut=1, fin=3), entree=21_000) for n in range(6)
    ]
    client = FauxClaude(*tours, message(conclusion()))
    Enqueteur(dossier, RACINE, client=client).enqueter()
    assert client.demandes[6]["tools"] == [CONCLURE]


def test_un_refus_arrete_l_enquete(dossier):
    with pytest.raises(EnqueteError):
        Enqueteur(dossier, RACINE, client=FauxClaude(message(stop="refusal"))).enqueter()


# ---------------------------------------------------------------------------
# Les outils, sur le vrai dépôt
# ---------------------------------------------------------------------------
@pytest.fixture
def enqueteur(dossier):
    try:
        sha = subprocess.run(
            ["git", "-C", str(RACINE), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("pas de dépôt git")
    dossier.sha = sha
    return Enqueteur(dossier, RACINE, client=FauxClaude())


def test_lire_fichier_reste_dans_le_depot(enqueteur):
    assert "1| " in enqueteur.lire_fichier("pyproject.toml", 1, 3)
    assert "2| " in enqueteur.lire_fichier("./pyproject.toml", 1, 3)
    for chemin in ("../secret", "/etc/passwd", ".env", ".env.example", "inexistant.py"):
        assert enqueteur.lire_fichier(chemin, 1, 5) == "Fichier inconnu au commit de l'exécution."


def test_chercher_code_traite_le_motif_comme_une_donnee(enqueteur, tmp_path):
    assert "pyproject.toml" in enqueteur.chercher_code("[project]")
    # Lu comme une option, ce motif ferait écrire git dans un fichier.
    cible = tmp_path / "sortie"
    _, erreur = enqueteur.executer("chercher_code", {"motif": f"--output={cible}"})
    assert not erreur and not cible.exists()


def test_voir_commit_se_limite_aux_commits_du_dossier(enqueteur):
    assert enqueteur.voir_commit("HEAD").startswith("Commit hors de la liste")


# ---------------------------------------------------------------------------
# Le déroulé
# ---------------------------------------------------------------------------
def lancer(monkeypatch, faux, *arguments):
    monkeypatch.setattr(astreinte, "_github", lambda: GitHub(DEPOT, "j", transport=faux))
    return astreinte.main(list(arguments))


def test_une_panne_qui_dure_ne_coute_qu_une_enquete(monkeypatch, dossier):
    corps = rapport.rediger(dossier)[1]
    faux = FauxGitHub(issues=[{"number": 3, "body": corps}])
    monkeypatch.setattr(astreinte, "_enqueter", lambda *_: pytest.fail("enquête relancée"))
    assert lancer(monkeypatch, faux, "diagnostiquer", "--execution", "5") == 0
    ((methode, adresse, donnees),) = faux.ecrits()
    assert adresse.endswith("/issues/3/comments") and "2e d'affilée" in donnees["body"]


def test_une_nouvelle_panne_ouvre_une_issue_puis_la_ferme_si_deja_retablie(monkeypatch):
    faux = FauxGitHub()
    monkeypatch.setattr(
        astreinte,
        "_enqueter",
        lambda *_: (
            None,
            "pas de clé d'API.",
            SimpleNamespace(usage=SimpleNamespace(cost_usd=lambda _: 0.0), modele="m"),
        ),
    )
    assert lancer(monkeypatch, faux, "diagnostiquer", "--execution", "5") == 0
    adresses = [a.rsplit("/repos/proprio/emissair/", 1)[1] for _, a, _ in faux.ecrits()]
    assert adresses == ["labels", "issues", "issues/12/comments", "issues/12"]
    assert faux.ecrits("PATCH")[0][2]["state"] == "closed"
    assert "Incident de 2 h 00" in faux.ecrits("POST")[2][2]["body"]


def test_retablir_ferme_les_issues_d_avant_le_succes(monkeypatch, dossier):
    ancienne = rapport.rediger(dossier)[1]
    future = ancienne.replace("2026-12-12T20:43:08", "2026-12-12T23:43:08")
    faux = FauxGitHub(issues=[{"number": 3, "body": ancienne}, {"number": 4, "body": future}])
    assert lancer(monkeypatch, faux, "retablir", "--execution", "6") == 0
    fermees = [a for m, a, _ in faux.ecrits("PATCH")]
    assert len(fermees) == 1 and fermees[0].endswith("/issues/3")


def test_retablir_ne_fait_rien_apres_un_echec(monkeypatch):
    faux = FauxGitHub(issues=[{"number": 3, "body": "<!-- astreinte {} -->"}])
    assert lancer(monkeypatch, faux, "retablir", "--execution", "5") == 0
    assert faux.ecrits() == []


# ---------------------------------------------------------------------------
# Les incidents, dans l'entrepôt de service et sur la page
# ---------------------------------------------------------------------------
def issue_de(dossier, **autres):
    titre, corps = rapport.rediger(dossier)
    return {
        "number": 3,
        "title": titre,
        "body": corps,
        "created_at": "2026-12-12T20:49:00Z",
        "closed_at": "2026-12-12T22:49:00Z",
        "html_url": f"https://github.com/{DEPOT}/issues/3",
        "depot": DEPOT,
    } | autres


def test_seules_les_issues_de_l_astreinte_deviennent_des_incidents(dossier):
    from emissair.astreinte import incidents

    assert incidents.ligne(issue_de(dossier))[0] == 3
    assert incidents.ligne(issue_de(dossier, body="ouverte à la main")) is None
    assert incidents.ligne(issue_de(dossier, html_url="https://piege.example/3")) is None
    assert incidents.lire(env={}) == []


def test_l_entrepot_de_service_range_les_incidents(dossier, tmp_path):
    import duckdb

    from emissair.warehouse import service

    source = tmp_path / "source.duckdb"
    with duckdb.connect(str(source)) as c:
        c.execute("create schema marts")
        c.execute("create table marts.fct_aircraft_positions as select now() as snapshot_at")
    cible = tmp_path / "service.duckdb"
    resume = service.construire(source, cible, incidents=[issue_de(dossier), {"number": 9}])
    assert resume["incidents"] == 1
    with duckdb.connect(str(cible), read_only=True) as c:
        titre, ferme = c.execute("select titre, ferme_le from pipeline.incidents").fetchone()
    assert titre.startswith("Collecte en échec") and ferme is not None


def test_la_page_dit_la_cause_sans_le_prefixe():
    from vues.sante import cause_enquetee

    assert cause_enquetee("Collecte en échec : Disque plein") == "Disque plein"
    assert cause_enquetee("Collecte en échec à l'étape « Publication »") == (
        "Panne à l'étape « Publication »"
    )
