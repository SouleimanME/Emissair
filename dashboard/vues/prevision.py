"""La prévision du trafic à 24 heures, et ce qu'elle valait les jours passés."""

from __future__ import annotations

import json
from typing import NamedTuple

import duckdb
import pandas as pd
import streamlit as st

from socle.entrepot import load
from socle.texte import decimal, jour_lisible, pourcent
from vues import dessins
from vues.dessins import entier

#: Heures observees tracees avant la prevision : deux jours situent la courbe.
PREVISION_CONTEXTE_H = 48


class Prevision(NamedTuple):
    """La dernière prévision publiée, et la série observée qui la précède."""

    doc: dict
    points: pd.DataFrame
    observe: pd.DataFrame


def derniere_prevision() -> Prevision | None:
    """Rien n'est calculé ici : la collecte prévoit, archive, et l'entrepôt de
    service porte le résultat (voir src/emissair/prevision.py)."""
    try:
        derniere = load("select document from prevision.derniere")
    except duckdb.CatalogException:
        return None
    if derniere.empty:
        return None
    doc = json.loads(derniere["document"].iloc[0])
    points = pd.DataFrame(doc["points"])
    points["heure"] = pd.to_datetime(points["heure"], utc=True)
    origine = pd.Timestamp(doc["origine"])
    observe = load(
        "select heure, en_vol from prevision.observe where heure > ? order by heure",
        (origine - pd.Timedelta(hours=PREVISION_CONTEXTE_H),),
    )
    return None if observe.empty or points.empty else Prevision(doc, points, observe)


def _a_l_heure(instant: pd.Timestamp) -> str:
    ici = instant.tz_convert(dessins.PARIS)
    return f"le {jour_lisible(ici)} à {ici.hour} h, heure de Paris"


def render_prevision() -> None:
    """Le ciel de demain : la courbe prévue, sous la lumière de Paris."""
    lue = derniere_prevision()
    with st.container(key="champ_trafic"):
        if lue is None:
            st.html(
                dessins.champ(
                    "Trafic",
                    "La journée du ciel, heure par heure",
                    "La collecte prévoit le trafic à chaque passage ; la première prévision "
                    "apparaîtra ici après la prochaine publication de l'entrepôt.",
                )
            )
            return
        points = lue.points
        dernier = points.iloc[-1]
        pic, creux = (points.loc[points["prevision"].agg(f)] for f in ("idxmax", "idxmin"))
        chiffres = (
            (
                f"{entier(dernier['bas'])} à {entier(dernier['haut'])}",
                "plage attendue, 8 fois sur 10",
            ),
            (entier(pic["prevision"]), f"au plus haut, {_a_l_heure(pic['heure'])}"),
            (entier(creux["prevision"]), f"au plus bas, {_a_l_heure(creux['heure'])}"),
        )
        st.html(
            f"""
            <div class="ouverture tete-trafic" data-champ="Trafic">
              <div role="heading" aria-level="1" class="grand">Avions en vol demain à la même heure</div>
              <b class="enorme">{entier(dernier["prevision"])}</b>
              <p>La courbe prévoit les {len(points)} prochaines heures. Derrière elle, le ciel est
              celui de Paris, heure par heure.</p>
            </div>
            {dessins.ciel_prevu(lue.observe, points)}
            <ul class="chiffres">{"".join(f"<li><b>{v}</b>{m}</li>" for v, m in chiffres)}</ul>
            """
        )


def render_fiabilite() -> None:
    """Ce que valait la prévision les jours passés, même quand elle perd."""
    lue = derniere_prevision()
    if lue is None:
        return
    doc, retenu = lue.doc, lue.doc["modele"]
    modeles = sorted(doc["evaluation"]["modeles"].items(), key=lambda kv: kv[1]["erreur_moyenne"])
    fort = max(m["erreur_moyenne"] for _, m in modeles) or 1
    barres = "".join(
        f"<li{' class=gagne' if nom == retenu else ''}><b>{LIBELLES_PREVISION.get(nom, nom)}"
        f"{', publié' if nom == retenu else ''}</b><strong>{pourcent(m['erreur_moyenne'])}</strong>"
        f'<i style="width:{100 * m["erreur_moyenne"] / fort:.0f}%"></i></li>'
        for nom, m in modeles
    )
    erreur = 100 * doc["evaluation"]["modeles"][retenu]["erreur_moyenne"]
    st.html(
        f"""
        <section class="deux"><div><h2>Sur cent avions, la prévision se trompe de
        {decimal(erreur, 0)}</h2><p class="doux">Mesuré sur quatre semaines, chacune prédite sans
        rien voir d'elle-même. Plus la barre est courte, mieux c'est.</p></div>
        <ul class="modeles">{barres}</ul></section>
        """
    )
    with st.expander("Le détail, semaine par semaine"):
        _detail(doc, modeles)


def _detail(doc: dict, modeles: list) -> None:
    """L'erreur de chaque modèle, semaine par semaine, puis celle des prévisions publiées."""
    semaines = [f"Du {jour_lisible(p['debut'])}" for p in doc["evaluation"]["plis"]]
    st.html(
        dessins.tableau(
            ("Modèle", *semaines, "En moyenne"),
            [
                (
                    LIBELLES_PREVISION.get(nom, nom),
                    *(pourcent(e) for e in m["erreur_par_pli"][: len(semaines)]),
                    pourcent(m["erreur_moyenne"]),
                )
                for nom, m in modeles
            ],
        )
        + "<p class=\"doux\">Écart entre le prévu et l'observé, rapporté à l'observé. Le modèle "
        "publié est réentraîné à chaque passage, et n'est publié que s'il bat la normale. La plage "
        "claire autour de la courbe vient de ses erreurs passées à la même échéance.</p>"
        + _en_conditions_reelles()
    )


def _en_conditions_reelles() -> str:
    reel = load(
        """
        select
            count(*) as heures,
            avg(abs(p.prevision - o.en_vol) / o.en_vol) as erreur,
            avg(abs(p.normale - o.en_vol) / o.en_vol) as erreur_normale,
            avg(case when o.en_vol between p.bas and p.haut then 1.0 else 0.0 end) as dans_plage,
            min(p.emise_le) as depuis
        from prevision.points as p
        join prevision.observe as o on o.heure = p.heure
        where o.en_vol > 0
        """
    ).iloc[0]
    if reel["heures"] < 24:
        return ""
    return (
        f"<h3>Depuis le {jour_lisible(reel['depuis'])}, une fois l'heure venue</h3>"
        + dessins.cartes(
            (
                "Erreur des prévisions publiées",
                pourcent(reel["erreur"]),
                f"Sur {entier(reel['heures'])} heures prévues puis observées",
            ),
            ("Erreur de la normale", pourcent(reel["erreur_normale"]), "La référence à battre"),
            ("Observé dans la plage", pourcent(reel["dans_plage"]), "L'objectif est de 80\u00a0%"),
        )
    )


LIBELLES_PREVISION = {
    "veille": "Même heure la veille",
    "saisonniere": "Normale des 4 semaines",
    "boosting": "Modèle entraîné",
}
