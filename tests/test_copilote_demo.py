"""Ce qui protège la démonstration publique : dépense bornée, conversation qui tient."""

from __future__ import annotations

import json

import anthropic
import httpx
import pytest

from emissair.agent.briefing import write_briefing
from emissair.agent.loop import CopilotAgent, Failed, Finished, ToolCall
from emissair.agent.quota import DailySpend, QuotaParVisiteur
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
        import garde_fous

        depense = DailySpend()
        monkeypatch.setattr(garde_fous, "daily_spend", lambda: depense)
        monkeypatch.setenv("SKYTRACE_AGENT_DAILY_BUDGET_USD", "0.5")
        depense.add("questions", 0.49)
        assert not garde_fous.budget_epuise()
        depense.add("questions", 0.01)
        assert garde_fous.budget_epuise()

    def test_des_questions_simultanees_ne_passent_pas_toutes(self):
        """Le cout maximal est reserve AVANT l'appel, pas constate apres."""
        depense = DailySpend()
        assert [depense.reserver("questions", 0.3, 1.0) for _ in range(5)] == [True] * 3 + [
            False
        ] * 2
        depense.regler("questions", 0.3, 0.05)
        assert depense.total() == pytest.approx(0.65)
        assert depense.reserver("questions", 0.3, 1.0), "la place rendue ressert"

    def test_une_reservation_reglee_apres_minuit(self):
        from datetime import date

        jour = [date(2026, 12, 14)]
        depense = DailySpend(today=lambda: jour[0])
        depense.reserver("questions", 0.3, 1.0)
        jour[0] = date(2026, 12, 15)
        assert depense.reserver("briefings", 0.1, 1.0)
        depense.regler("questions", 0.3, 0.05)
        assert depense.total() == pytest.approx(0.1), "jamais de depense negative"

    def test_une_question_trop_chere_est_arretee(self, boite):  # noqa: F811
        tour = message(outil("t", "pipeline_status"), stop="tool_use")
        agent = CopilotAgent(boite, client=FauxClient(tour, tour, tour), max_cost_usd=1e-6)
        fin = derouler(agent, "q")[-1]
        assert isinstance(fin, Failed) and fin.kind == "cout"
        assert len(agent.client.requetes) == 1
        assert agent.usage.cost_usd(agent.model) > 0

    def test_la_consigne_se_relit_d_un_visiteur_a_l_autre(self, boite):  # noqa: F811
        client = FauxClient(message(texte("a")))
        derouler(CopilotAgent(boite, client=client), "q")
        (bloc,) = client.requetes[0]["system"]
        assert bloc["cache_control"] == {"type": "ephemeral"}

    def test_une_poussee_a_chaud_ne_garde_pas_l_ancien_compteur(self, monkeypatch):
        """Le code se recharge sans redémarrer ; l'objet en mémoire doit suivre."""
        import garde_fous

        avant = garde_fous.daily_spend()
        assert garde_fous.daily_spend() is avant

        class DailySpendNeuf(DailySpend): ...

        monkeypatch.setattr(garde_fous, "DailySpend", DailySpendNeuf)
        assert isinstance(garde_fous.daily_spend(), DailySpendNeuf)


class TestVisiteur:
    @pytest.mark.parametrize(
        ("directe", "relais", "attendu"),
        [
            ("81.2.69.142", None, "81.2.69.142"),
            ("10.0.0.4", "81.2.69.142, 10.0.0.1", "81.2.69.142"),
            # Ce qu'un visiteur ecrit lui-meme reste a gauche : ignore.
            (None, "8.8.8.8, 81.2.69.142, 10.0.0.1", "81.2.69.142"),
            # Deux adresses d'un meme abonne IPv6 comptent pour un visiteur.
            ("2a01:cb00:1:2:aaaa::1", None, "2a01:cb00:1:2::/64"),
            ("2a01:cb00:1:2:bbbb::9", None, "2a01:cb00:1:2::/64"),
            # Que des adresses internes : on ne confond pas tout le monde.
            ("10.0.0.4", "192.168.1.1", None),
            (None, "n'importe quoi", None),
            (None, None, None),
        ],
    )
    def test_adresse(self, directe, relais, attendu):
        import garde_fous

        assert garde_fous.adresse_publique(directe, relais) == attendu

    def test_un_visiteur_epuise_son_compte_et_pas_celui_des_autres(self):
        from datetime import date

        jour = [date(2026, 12, 14)]
        quota = QuotaParVisiteur(2, today=lambda: jour[0])
        quota.consume("a")
        quota.consume("a")
        assert (quota.remaining("a"), quota.remaining("b")) == (0, 2)
        jour[0] = date(2026, 12, 15)
        assert quota.remaining("a") == 2


class TestLaPage:
    """La page entière, avec un faux Claude : ce qu'un spammeur essaierait."""

    @pytest.fixture
    def page(self, mini_warehouse, monkeypatch):
        from streamlit.testing.v1 import AppTest

        import copilote
        import garde_fous

        base, dbt = mini_warehouse
        depense = DailySpend()
        visiteurs = QuotaParVisiteur(3)
        client = FauxClient(*[message(texte("Réponse."))] * 20)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "essai")
        monkeypatch.setattr(garde_fous, "daily_spend", lambda: depense)
        monkeypatch.setattr(garde_fous, "quota_visiteurs", lambda: visiteurs)
        monkeypatch.setattr(copilote, "anthropic_client", lambda: client)
        monkeypatch.setattr(garde_fous, "SESSION_LIMIT", 2)
        monkeypatch.setattr(garde_fous, "visiteur", lambda: "moi")

        def rendu(base, dbt):
            from pathlib import Path

            import copilote

            copilote.page_copilot(Path(base), Path(dbt), None)

        def ouvrir():
            return AppTest.from_function(
                rendu, args=(str(base), str(dbt)), default_timeout=30
            ).run()

        return ouvrir, client, depense

    @staticmethod
    def forcer(at, question):
        """Pose la question même si le champ est grisé, comme un client trafiqué."""
        at.chat_input[0].proto.disabled = False
        return at.chat_input[0].set_value(question).run()

    def test_nouvelle_conversation_ne_rend_pas_de_questions(self, page):
        ouvrir, client, _ = page
        at = ouvrir()
        at.chat_input[0].set_value("une").run()
        at.button(key="copilote_raz").click().run()
        at.chat_input[0].set_value("deux").run()
        assert not at.exception
        assert at.chat_input[0].disabled
        at.button(key="copilote_raz").click().run()
        self.forcer(at, "trois")
        assert len(client.requetes) == 2

    def test_recharger_la_page_non_plus(self, page):
        ouvrir, client, _ = page
        for _ in range(5):
            self.forcer(ouvrir(), "encore")
        assert len(client.requetes) == 3

    def test_une_question_demesuree_est_coupee(self, page):
        ouvrir, client, depense = page
        ouvrir().chat_input[0].set_value("a" * 5_000).run()
        assert len(client.requetes[0]["messages"][-1]["content"]) == 500
        assert 0 < depense.total() < 0.3, "la reservation est remplacee par le cout reel"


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
