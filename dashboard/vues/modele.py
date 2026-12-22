"""Le classifieur « avion de ligne ou aviation générale » : ce qu'il vaut aujourd'hui."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from socle.entrepot import load
from socle.texte import jour_lisible, nombre, pourcent, virgule
from vues import dessins
from vues.dessins import Barre

AUTRES = {"Autre": "Autres constructeurs"}


def render_model_drift() -> None:
    """Le modèle face à la donnée d'aujourd'hui, et selon le nombre de relevés.

    Tout vient de `marts.fct_aircraft_predictions` : le conteneur qui sert le site
    n'a aucun fichier de modèle, ses scores voyagent donc avec les prédictions.
    """
    etat = load(
        """
        select
            max(model_trained_at)          as version,
            max(model_score)               as score_test,
            max(training_commercial_share) as part_entrainement,
            count(*)                       as appareils,
            avg(predicted_commercial)      as part_predite,
            avg(case when agrees_with_declared then 1.0 else 0.0 end)
                filter (where agrees_with_declared is not null)   as accord,
            count(*) filter (where agrees_with_declared is null)  as sans_etiquette
        from marts.fct_aircraft_predictions
        """
    ).iloc[0]
    if not int(etat["appareils"]):
        return

    cohortes = load(
        """
        select least(observations, 3) as vues, count(*) as appareils,
               max(score_for_this_aircraft) as fiabilite
        from marts.fct_aircraft_predictions
        group by vues order by vues
        """
    )
    desaccords = load(
        """
        select declared_group as constructeur, count(*) as appareils
        from marts.fct_aircraft_predictions
        where agrees_with_declared = false
          and (probability_commercial > 0.9 or probability_commercial < 0.1)
        group by constructeur
        order by appareils desc
        limit 6
        """
    )
    ecart = 100 * float(etat["part_predite"] - etat["part_entrainement"])
    entraine = jour_lisible(pd.Timestamp(etat["version"]))
    mesures = dessins.cartes(
        (
            "D'accord avec le registre",
            pourcent(etat["accord"]),
            "Là où le constructeur est déclaré",
        ),
        (
            "Classés avions de ligne",
            pourcent(etat["part_predite"]),
            f"{virgule(ecart, 1, '+')} points depuis l'entraînement",
        ),
        (
            "Appareils classés sans registre",
            nombre(etat["sans_etiquette"]),
            "La base ne donne pas leur constructeur",
        ),
    )
    vues = {1: "Vus une fois", 2: "Vus deux fois", 3: "Vus trois fois ou plus"}
    # `fiabilite` est une exactitude équilibrée : 50 % vaut un tirage à pile ou face.
    fiabilite = dessins.classement(
        [
            Barre(
                vues[int(c.vues)],
                float(c.fiabilite),
                f"{100 * c.fiabilite:.0f}\u00a0%",
                note=f"{nombre(c.appareils)} appareils",
            )
            for c in cohortes.itertuples()
        ],
        "Exactitude selon le nombre de relevés",
        fort=1,
    )
    francs = dessins.classement(
        [
            Barre(
                AUTRES.get(d.constructeur, d.constructeur),
                d.appareils,
                nombre(d.appareils),
                ton="gris",
            )
            for d in desaccords.itertuples()
        ],
        "Désaccords par constructeur",
    )
    st.html(
        "<section><h2>Un modèle reconnaît les avions de ligne</h2>"
        '<p class="doux">Il classe chaque appareil d\'après son altitude et sa vitesse. Entraîné le '
        f"{entraine}, il atteint {100 * float(etat['score_test']):.0f}\u00a0% d'exactitude équilibrée "
        "sur des appareils qu'il n'avait jamais vus. Si l'accord avec le registre baisse, il faut "
        f"le réentraîner.</p>{mesures}"
        '<div class="paire alignee"><div><h3>Juste, selon le nombre de relevés</h3>'
        '<p class="doux">Exactitude équilibrée, mesurée séparément sur chaque groupe.</p>'
        f"{fiabilite}</div>"
        + (
            "<div><h3>Où il contredit le registre</h3>"
            '<p class="doux">Le registre range les hélicoptères Airbus avec les avions de ligne, à '
            "cause de leur marque, et classe ailleurs des avions de ligne plus rares, comme le "
            f"MD-11.</p>{francs}</div>"
            if len(desaccords)
            else ""
        )
        + "</div></section>"
    )
