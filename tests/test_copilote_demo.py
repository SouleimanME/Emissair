"""Ce qui protège la démonstration publique : dépense bornée, conversation qui tient."""

from __future__ import annotations

import json

import anthropic
import httpx
import pytest

from skytrace.agent.briefing import write_briefing
from skytrace.agent.loop import CopilotAgent, Failed, Finished, ToolCall
from skytrace.agent.quota import DailySpend
from test_agent_evals import FauxClientBriefing
from test_agent_loop import FauxClient, boite, derouler, message, outil, texte  # noqa: F401


def erreur(code: int, texte: str) -> anthropic.APIStatusError:
    reponse = httpx.Response(code, request=httpx.Request("POST", "http://essai"))
    classe = anthropic.BadRequestError if code == 400 else anthropic.APIStatusError
    return classe(texte, response=reponse, body=None)


class ClientEnPanne(FauxClient):
    """Rejoue ses réponses, puis lève l'erreur donnée."""

    def __init__(self, panne: Exception, *reponses):
        super().__init__(*reponses)
        self.panne = panne

    def stream(self, **parametres):
        if not self.reponses:
            raise self.panne
        return super().stream(**parametres)


class TestConversationQuiTient:
    """L'API refuse un historique où un appel d'outil n'a pas son résultat."""

    def test_une_panne_ne_laisse_rien_dans_l_historique(self, boite):  # noqa: F811
        historique: list = [{"role": "user", "content": "avant"}]
        client = ClientEnPanne(
            erreur(500, "panne"), message(outil("t1", "pipeline_status"), stop="tool_use")
        )
        evenements = derouler(CopilotAgent(boite, client=client), "q", historique)
        assert isinstance(evenements[-1], Failed)
        assert historique == [{"role": "user", "content": "avant"}]

    def test_une_page_quittee_en_plein_appel_non_plus(self, boite):  # noqa: F811
        historique: list = []
        client = FauxClient(message(outil("t1", "pipeline_status"), stop="tool_use"))
        for evenement in CopilotAgent(boite, client=client).run("q", historique):
            if isinstance(evenement, ToolCall):
                break
        assert historique == []

    def test_une_reponse_obtenue_y_entre(self, boite):  # noqa: F811
        historique: list = []
        fin = derouler(
            CopilotAgent(boite, client=FauxClient(message(texte("A.")))), "q", historique
        )[-1]
        assert isinstance(fin, Finished)
        assert [m["role"] for m in historique] == ["user", "assistant"]

    @pytest.mark.parametrize(
        ("panne", "code"),
        [
            (erreur(400, "Your credit balance is too low to access the API."), "credit"),
            (erreur(402, "billing"), "credit"),
            (erreur(529, "overloaded"), "surcharge"),
            (erreur(500, "panne"), "api"),
            (httpx.RemoteProtocolError("coupe"), "reseau"),
        ],
    )
    def test_chaque_panne_se_dit_en_clair(self, boite, panne, code):  # noqa: F811
        (fin,) = derouler(CopilotAgent(boite, client=ClientEnPanne(panne)), "q")
        assert fin.kind == code


class TestDepenseBornee:
    def test_le_total_additionne_tous_les_usages(self):
        depense = DailySpend()
        depense.add("questions", 0.10)
        depense.add("briefings", 0.02)
        depense.add("lectures", None)
        assert depense.total() == pytest.approx(0.12)

    def test_le_plafond_en_dollars_coupe_les_appels(self, monkeypatch):
        import copilote

        depense = DailySpend()
        monkeypatch.setattr(copilote, "daily_spend", lambda: depense)
        monkeypatch.setenv("SKYTRACE_AGENT_DAILY_BUDGET_USD", "0.5")
        depense.add("questions", 0.49)
        assert not copilote.budget_epuise()
        depense.add("questions", 0.01)
        assert copilote.budget_epuise()


class Redactions(FauxClientBriefing):
    """Rend un document différent à chaque appel."""

    def __init__(self, *contenus):
        super().__init__(None)
        self.contenus, self.appels = list(contenus), 0

    def create(self, **parametres):
        self.contenu = self.contenus[self.appels]
        self.appels += 1
        return super().create(**parametres)


FAITS = {"en_vol": [{"dernier": 8494, "moyenne_24h": 7193}]}


def brief(resume: str, *chiffres: str) -> dict:
    points = [{"etiquette": "x", "chiffre": c, "texte": "y"} for c in chiffres]
    return {"titre": "Trafic", "resume": resume, "points": points, "vigilance": ""}


class TestBriefingVerifie:
    def test_juste_du_premier_coup_un_seul_appel(self):
        client = Redactions(brief("8 494 avions en vol.", "7 193"))
        assert len(write_briefing(FAITS, client=client).points) == 1
        assert client.appels == 1

    def test_un_point_invente_est_corrige_sinon_retire(self):
        client = Redactions(*[brief("8 494 avions.", "7 193", "987 654")] * 2)
        assert [p["chiffre"] for p in write_briefing(FAITS, client=client).points] == ["7 193"]
        assert client.appels == 2
        assert "987654" in json.dumps(client.requete["messages"][-1]["content"])

    def test_un_resume_faux_ne_parait_pas(self):
        with pytest.raises(RuntimeError):
            write_briefing(FAITS, client=Redactions(*[brief("55 555 avions.", "7 193")] * 2))

    def test_modele_economique_sans_repli(self):
        client = Redactions(brief("8 494 avions.", "7 193"))
        assert write_briefing(FAITS, client=client).model == "claude-haiku-5-5"
        assert "fallbacks" not in client.requete
