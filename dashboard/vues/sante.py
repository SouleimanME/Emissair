"""La santé du pipeline : passages, coût de l'IA, ponctualité, couverture, signal."""

from __future__ import annotations

import json
import re
from itertools import groupby

import duckdb
import pandas as pd
import streamlit as st

import garde_fous
from socle.entrepot import load
from socle.reglages import SCHEDULE_MINUTES
from socle.texte import (
    decimal,
    dollars,
    duree_lisible,
    jour_lisible,
    moment_lisible,
    nombre,
    pluriel,
    pourcent,
)
from vues import dessins
from vues.dessins import Barre, Html

#: Le code interne de l'entrepôt, et ce qu'il veut dire.
DETRESSES = {
    "urgence generale": "Urgence (7700)",
    "panne radio": "Panne radio (7600)",
    "detournement": "Détournement (7500)",
}
DETRESSES_MAX = 6

#: Fenêtre de la page : deux semaines, pour voir une tendance et les pannes récentes.
SANTE_JOURS = 14
INCIDENTS_MAX = 6
ENQUETES_MAX = 4

TESTS = ("tests_avert", "tests_echec", "tests_erreur")


# ---------------------------------------------------------------------------
# Les passages
# ---------------------------------------------------------------------------
def _categorie_passage(ligne) -> str:
    if ligne["issue"] != "réussi":
        # Un contrôle qui arrête des données douteuses a fait son travail.
        fautifs = (ligne["tests_echec"] or 0) + (ligne["tests_erreur"] or 0)
        return "arrêté" if fautifs > 0 else "échec"
    if (ligne["tests_avert"] or 0) > 0:
        return "réussi, avec avertissements"
    return "réussi"


def charger_passages() -> pd.DataFrame:
    """Les passages des deux dernières semaines, chacun avec sa catégorie."""
    try:
        passages = load(
            "select * from pipeline.passages "
            "where debut > now() - to_days(cast(? as integer)) order by debut",
            (SANTE_JOURS,),
        )
    except duckdb.CatalogException:
        return pd.DataFrame()
    if passages.empty:
        return passages
    return passages.assign(
        categorie=passages.fillna({c: 0 for c in TESTS}).apply(_categorie_passage, axis=1)
    )


def passages_par_jour() -> pd.DataFrame:
    """Un jour par ligne, une issue par colonne ; les jours sans passage comptent zéro."""
    passages = charger_passages()
    if passages.empty:
        return pd.DataFrame()
    jours = passages["debut"].dt.tz_convert("Europe/Paris").dt.normalize().dt.tz_localize(None)
    table = passages.groupby([jours, "categorie"]).size().unstack(fill_value=0)
    return table.reindex(pd.date_range(jours.min(), jours.max()), fill_value=0)


def render_passages() -> None:
    """Le champ des Coulisses : deux semaines de passages, un bloc chacun."""
    par_jour = passages_par_jour()
    with st.container(key="champ_coulisses"):
        titre = "Le pipeline tourne chaque heure, et ses pannes restent affichées"
        if par_jour.empty:
            st.html(
                dessins.champ(
                    "Coulisses",
                    titre,
                    "Les premiers passages apparaîtront ici après la prochaine publication de "
                    "l'entrepôt.",
                )
            )
            return
        n = {c: int(par_jour[c].sum()) if c in par_jour else 0 for c in ("arrêté", "échec")}
        chapeau = (
            "Une colonne par jour, un bloc par passage. En bleu, tout s'est bien passé. En rose, "
            f"la collecte est tombée en panne : {n['échec']} fois en {len(par_jour)} jours."
        )
        if n["arrêté"]:
            chapeau += (
                f" En blanc, un contrôle a arrêté des données douteuses : {n['arrêté']} fois."
            )
        st.html(dessins.champ("Coulisses", titre, chapeau) + dessins.passages(par_jour))


def render_pipeline_health() -> None:
    """Les chiffres des passages, les pannes et le coût de l'IA."""
    passages = charger_passages()
    if passages.empty:
        return
    st.html(
        "<section><h2>La santé du pipeline</h2>"
        f"{_mesures(passages)}{_incidents(passages)}{_enquetes()}</section>"
    )
    _render_cout_ia()


def _mesures(passages: pd.DataFrame) -> str:
    semaine = passages[passages["debut"] > passages["debut"].max() - pd.Timedelta(days=7)]
    reussis = int((semaine["issue"] == "réussi").sum())
    dernier = passages.iloc[-1]["debut"].tz_convert("UTC")
    mesures = [
        (
            "Passages réussis en 7 jours",
            f"{reussis} sur {len(semaine)}",
            f"Le dernier : {moment_lisible(dernier)}",
        )
    ]
    testes = passages.dropna(subset=["tests_ok"])
    if not testes.empty:
        t = testes.iloc[-1]
        total = int(t["tests_ok"] + t["tests_avert"] + t["tests_echec"] + t["tests_erreur"])
        mesures.append(
            (
                "Contrôles réussis au dernier passage",
                f"{int(t['tests_ok'])} sur {total}",
                f"{pluriel(int(t['tests_avert']), 'avertissement')}, sans arrêt de la publication"
                if t["tests_avert"]
                else "",
            )
        )
    duree = passages.loc[passages["issue"] == "réussi", "duree_s"].median()
    if pd.notna(duree):
        mesures.append(
            (
                "Durée médiane d'un passage",
                f"{decimal(duree / 60)} min",
                "Collecte, transformation et contrôles",
            )
        )
    credits_ = passages["credits_restants"].dropna()
    if len(credits_):
        mesures.append(
            (
                "Crédits OpenSky restants",
                nombre(credits_.iloc[-1]),
                f"Au plus bas en {SANTE_JOURS} jours : {nombre(credits_.min())}",
            )
        )
    return dessins.cartes(*mesures)


#: Ce qu'un contrôle dbt en échec veut dire, d'après le début de son nom.
CONTROLES = {
    "relationships": "Clé sans correspondance",
    "unique": "Doublons",
    "not_null": "Valeurs manquantes",
    "accepted": "Valeurs hors bornes",
}


def cause_lisible(ligne) -> str:
    """Pourquoi un passage n'a rien publié, en quelques mots ; le journal a le détail."""
    brute = next(
        (str(ligne[c]) for c in ("erreurs", "exception") if pd.notna(ligne.get(c)) and ligne[c]),
        "",
    )
    if "failed to offload" in brute:
        return "Disque plein pendant la transformation"
    controle = re.search(r"(\S+) : Got (\d+) results?", brute)
    if controle:
        nom, lignes = controle.groups()
        quoi = next((dit for debut, dit in CONTROLES.items() if nom.startswith(debut)), None)
        return f"{quoi or 'Contrôle en échec'} ({pluriel(int(lignes), 'ligne')})"
    if brute:
        return brute.splitlines()[0][:120]
    return "Contrôle en échec" if ligne["categorie"] == "arrêté" else "Cause non consignée"


def _periode(debut, fin) -> str:
    debut, fin = debut.tz_convert("UTC"), fin.tz_convert("UTC")
    if debut == fin:
        return moment_lisible(debut)
    if debut.date() == fin.date():
        return f"{jour_lisible(debut)}, de {debut:%H} h {debut:%M} à {fin:%H} h {fin:%M} UTC"
    return f"Du {jour_lisible(debut)} au {jour_lisible(fin)}"


def _incidents(passages: pd.DataFrame) -> str:
    """Les pannes et les arrêts, les passages consécutifs de même cause réunis."""
    rates = [ligne for _, ligne in passages[passages["issue"] != "réussi"].iterrows()]
    if not rates:
        return f'<p class="doux">Aucune panne en {SANTE_JOURS} jours.</p>'
    lignes = []
    for cause, suite in groupby(rates, key=cause_lisible):
        groupe = list(suite)
        lien = str(groupe[-1]["execution"] or "")
        lignes.append(
            (
                _periode(groupe[0]["debut"], groupe[-1]["debut"]),
                cause,
                nombre(len(groupe)),
                Html(f'<a href="{dessins.texte(lien)}">Voir le journal</a>')
                if lien.startswith("https://github.com/")
                else "",
            )
        )
    return (
        "<h3>Les dernières pannes</h3>"
        + dessins.tableau(
            ("Quand", "Cause", "Passages", "Exécution"), lignes[-INCIDENTS_MAX:][::-1]
        )
        + '<p class="doux">Un passage raté ne publie rien : le site garde les données du '
        "précédent.</p>"
    )


def cause_enquetee(titre: str) -> str:
    """« Disque plein » pour « Collecte en échec : Disque plein »."""
    cause = re.sub(r"^\S+ en échec\s*:\s*", "", titre)
    return re.sub(r"^\S+ en échec à l'étape", "Panne à l'étape", cause)


def _enquetes() -> str:
    """Les issues de l'agent d'astreinte : une enquête par panne."""
    try:
        incidents = load(
            "select titre, ouvert_le, ferme_le, lien from pipeline.incidents "
            "order by ouvert_le desc limit ?",
            (ENQUETES_MAX,),
        )
    except duckdb.Error:  # entrepôt publié avant l'astreinte
        return ""
    texte = (
        "<h3>Les enquêtes de l'astreinte</h3><p>À chaque panne, un agent Claude lit le "
        "journal, l'historique et le code, puis ouvre une issue publique : la cause "
        "probable, des extraits vérifiés mot pour mot, une correction. L'issue se ferme "
        "quand la collecte repart.</p>"
    )
    if incidents.empty:
        return texte + '<p class="doux">Aucune panne depuis sa mise en service.</p>'
    lignes = []
    for i in incidents.itertuples():
        if pd.notna(i.ferme_le):
            minutes = (i.ferme_le - i.ouvert_le).total_seconds() / 60
            # Ouverte et refermée dans la foulée : la collecte était déjà repartie.
            etat = "Déjà repartie" if minutes < 5 else f"Résolue en {duree_lisible(round(minutes))}"
        else:
            etat = "En cours"
        lien = str(i.lien)
        lignes.append(
            (
                moment_lisible(i.ouvert_le.tz_convert("UTC")),
                cause_enquetee(str(i.titre)),
                etat,
                Html(f'<a href="{dessins.texte(lien)}">Lire l\'enquête</a>')
                if lien.startswith("https://github.com/")
                else "",
            )
        )
    return texte + dessins.tableau(("Enquête ouverte", "Cause probable", "État", "Enquête"), lignes)


def _render_cout_ia() -> None:
    """Ce que coûte le modèle : le journal (archivé) et le copilote (en mémoire)."""
    phrases = []
    try:
        editions = load("select edition from journal.editions order by jour desc limit ?", (30,))
    except duckdb.CatalogException:
        editions = pd.DataFrame()
    if not editions.empty:
        docs = [json.loads(e) for e in editions["edition"]]
        cout = sum(float(e.get("cout_usd") or 0) for e in docs)
        verifies = sum(int(e.get("verification", {}).get("chiffres_verifies") or 0) for e in docs)
        # Les intertitres des paragraphes retirés : on en compte le nombre.
        retires = sum(len(e.get("verification", {}).get("paragraphes_retires") or []) for e in docs)
        phrases.append(
            f"Le journal du ciel a coûté {dollars(cout)} pour {pluriel(len(docs), 'édition')}. "
            f"{pluriel(verifies, 'chiffre vérifié', 'chiffres vérifiés')} contre les tables, "
            f"{pluriel(retires, 'paragraphe retiré', 'paragraphes retirés') if retires else 'aucun paragraphe retiré'} "
            "faute de preuve."
        )
    questions = garde_fous.daily_spend().snapshot().get("questions")
    phrases.append(
        f"Le copilote a répondu à {pluriel(int(questions['appels']), 'question')} aujourd'hui, "
        f"pour {dollars(questions['cout_usd'])}."
        if questions
        else "Aucune question au copilote aujourd'hui."
    )
    st.html(
        "<section><h3>Ce que coûte l'IA</h3>"
        + "".join(f"<p>{dessins.texte(p)}</p>" for p in phrases)
        + "</section>"
    )


# ---------------------------------------------------------------------------
# La ponctualité
# ---------------------------------------------------------------------------
#: Du plus frais au plus tardif : du bleu, puis l'ambre quand l'attente se voit.
RETARDS = ("#8FBDF5", "#5F8FD0", "#C99A5B", "#E8B45C", "#EA7A4C")


def render_collection_punctuality() -> None:
    """L'écart réel entre deux relevés, à côté de la cadence visée."""
    ecarts = load(
        """
        with releves as (
            select distinct snapshot_at from marts.fct_aircraft_positions
        )
        select epoch(snapshot_at - lag(snapshot_at) over (order by snapshot_at)) / 60 as minutes
        from releves
        qualify minutes is not null
        """
    )["minutes"]
    if len(ecarts) < 5:
        return

    ponctuel = min(SCHEDULE_MINUTES + 5, 2 * SCHEDULE_MINUTES - 1)
    bornes = [0, ponctuel, *(k * SCHEDULE_MINUTES for k in (2, 4, 8)), float("inf")]
    en_mots = [duree_lisible(b) for b in bornes[1:-1]]
    noms = [
        f"Moins de {en_mots[0]}",
        *(f"De {a} à {b}" for a, b in zip(en_mots, en_mots[1:], strict=False)),
        f"Plus de {en_mots[-1]}",
    ]
    parts = (
        pd.cut(ecarts, bins=bornes, labels=noms, right=False)
        .value_counts(normalize=True)
        .reindex(noms)
    )
    st.html(
        f"<section><h2>{100 * parts.iloc[0]:.0f}\u00a0% des relevés arrivent à l'heure</h2>"
        f'<p class="doux">Un relevé est prévu toutes les {SCHEDULE_MINUTES} minutes ; l\'écart '
        f"médian est de {ecarts.median():.0f} minutes. Une tâche horaire extérieure à GitHub lance "
        "la collecte : l'ordonnanceur de GitHub, seul, la décalait souvent de une à trois heures.</p>"
        + dessins.bande(
            [
                Barre(nom, part, pourcent(part), couleur=teinte)
                for (nom, part), teinte in zip(parts.items(), RETARDS, strict=True)
            ],
            "Écart entre deux relevés",
        )
        + "</section>"
    )


# ---------------------------------------------------------------------------
# Le signal et la couverture
# ---------------------------------------------------------------------------
def render_signal_section() -> None:
    """L'âge des positions reçues et les codes de détresse."""
    st.html(f'<section class="paire"><div>{_signal()}</div><div>{_detresses()}</div></section>')


def _signal() -> str:
    tranches = load(
        """
        select
            case
                when position_age_seconds <= 5   then 0
                when position_age_seconds <= 30  then 1
                when position_age_seconds <= 60  then 2
                when position_age_seconds <= 300 then 3
                else 4
            end as rang,
            count(*) as positions
        from marts.fct_aircraft_positions
        group by rang
        """
    ).set_index("rang")["positions"]
    noms = ("Moins de 5 s", "De 5 à 30 s", "De 30 s à 1 min", "De 1 à 5 min", "Plus de 5 min")
    total = max(float(tranches.sum()), 1)
    parts = [float(tranches.get(k, 0)) / total for k in range(len(noms))]
    return (
        f"<h2>{100 * parts[0]:.0f}\u00a0% des positions ont moins de 5 secondes</h2>"
        "<p class=\"doux\">Le temps entre l'émission par l'avion et le relevé. Au-delà de cinq "
        "minutes, l'avion a quitté la zone couverte : la position n'est pas affichée.</p>"
        + dessins.bande(
            [
                Barre(nom, part, pourcent(part), couleur=teinte)
                for nom, part, teinte in zip(noms, parts, RETARDS, strict=True)
            ],
            "Âge des positions reçues",
        )
    )


def _detresses() -> str:
    detresses = load(
        """
        select p.emergency_kind, p.snapshot_at, p.callsign, p.aircraft_icao24, a.airline_name
        from marts.fct_aircraft_positions p
        left join marts.dim_aircraft a using (aircraft_icao24)
        where p.emergency_kind is not null
        order by p.snapshot_at desc
        """
    )
    if detresses.empty:
        return (
            "<h2>Aucun code de détresse</h2>"
            '<p class="doux">Aucun avion observé n\'a émis de code 7500, 7600 ou 7700.</p>'
        )
    par_code = detresses.groupby("emergency_kind")["aircraft_icao24"].nunique()
    comptes = [Barre(nom, n := int(par_code.get(c, 0)), nombre(n)) for c, nom in DETRESSES.items()]
    recentes = [
        (
            moment_lisible(d.snapshot_at.tz_convert("UTC")),
            DETRESSES.get(d.emergency_kind, d.emergency_kind).split(" (")[0],
            ", ".join(str(v) for v in (d.callsign, d.airline_name) if pd.notna(v))
            or "Sans indicatif",
        )
        for d in detresses.head(DETRESSES_MAX).itertuples()
    ]
    return (
        f"<h2>{nombre(detresses['aircraft_icao24'].nunique())} avions ont émis un code de détresse</h2>"
        '<p class="doux">Un code est un signal, pas un fait : la plupart des 7500 viennent d\'une '
        "erreur de saisie dans le cockpit.</p>"
        + dessins.classement(comptes, "Avions par code de détresse")
        + "<h3>Les derniers codes émis</h3>"
        + dessins.tableau(("Relevé", "Code", "Vol"), recentes)
    )


def render_coverage() -> None:
    """D'où viennent les positions, région par région."""
    couverture = load(
        """
        select
            case
                when longitude between -30 and 45   and latitude between 35 and 72  then 'Europe'
                when longitude between -170 and -50 and latitude between 15 and 72  then 'Amérique du Nord'
                when longitude between 45 and 150   and latitude between 0 and 55   then 'Asie'
                when longitude between -90 and -30  and latitude between -60 and 15 then 'Amérique du Sud'
                when longitude between 110 and 180  and latitude between -50 and 0  then 'Océanie'
                when longitude between -20 and 55   and latitude between -40 and 35 then 'Afrique'
                else 'Océans et pôles'
            end      as region,
            count(*) as positions
        from marts.fct_aircraft_positions
        where not is_position_stale
        group by 1
        order by positions desc
        """
    )
    if couverture.empty:
        return
    total = float(couverture["positions"].sum())
    deux = couverture.head(2)
    zones = load("select distinct ingestion_region as zone from marts.fct_aircraft_positions")
    melange = (
        f"<p><strong>Attention : l'historique mélange {len(zones)} zones de collecte.</strong> Les "
        "écarts entre relevés de zones différentes viennent du cadrage, pas du trafic.</p>"
        if len(zones) > 1
        else ""
    )
    st.html(
        f"<section><h2>{100 * deux['positions'].sum() / total:.0f}\u00a0% des positions viennent de "
        "deux régions</h2>"
        '<p class="doux">OpenSky repose sur des récepteurs de bénévoles, nombreux en Europe et en '
        "Amérique du Nord, rares ailleurs. Les volumes se comparent donc à l'intérieur d'une "
        f"région, pas d'une région à l'autre.</p>{melange}"
        + dessins.bande(
            [
                Barre(r.region, r.positions, pourcent(r.positions / total))
                for r in couverture.itertuples()
            ],
            "Part des positions, par région",
        )
        + "</section>"
    )
