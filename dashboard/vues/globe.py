"""Le globe de la page d'accueil et la fiche de l'avion qu'on y choisit."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import ciel
import couches
from socle.entrepot import load
from socle.reglages import logger
from socle.texte import moment_lisible
from vues.fiche import AVION_SQL, premier_appareil, render_aircraft_card
from vues.parcours import lignes_horaires, vol_de


def _ciel_etat(cle: str):
    """Une valeur d'etat du globe, telle que le navigateur l'a posee."""
    etat = st.session_state.get("ciel")
    try:
        return etat.get(cle) if etat is not None else None
    except (AttributeError, KeyError, TypeError):
        return None


def _ciel_demande_temps() -> None:
    # Seul `True` compte : le navigateur n'impose rien d'autre que d'ajouter
    # le timelapse a la page de CETTE session.
    if _ciel_etat("temps") is True:
        st.session_state["ciel_temps"] = True


def _ciel_demande_suivi() -> None:
    # Valide ici, avant toute requete : six chiffres hexadecimaux ou rien.
    st.session_state["ciel_suivi"] = ciel.icao_valide(_ciel_etat("suivi"))


def _ciel_efface_surligne() -> None:
    if _ciel_etat("surligne_efface") is not None:
        st.session_state.pop("ciel_surligne", None)


def _couche(requete: str, mise_en_forme):
    """Une couche du globe, ou None : une couche absente n'emporte pas le globe."""
    try:
        return mise_en_forme(load(requete))
    except Exception:  # noqa: BLE001 - une couche est un ajout
        logger.exception("Couche du globe indisponible")
        return None


def avion_du_globe(icao24: str) -> dict | None:
    """L'avion suivi sur le globe, a son dernier releve."""
    requete = AVION_SQL + " where p.aircraft_icao24 = ? order by p.snapshot_at desc limit 1"
    return premier_appareil(load(requete, (icao24,)))


def _demander_complete() -> None:
    st.session_state["ciel_complete"] = True


def _fermer_pose() -> None:
    st.session_state["ciel_suivi"] = None


@st.dialog("Dernière position connue", width="large", on_dismiss=_fermer_pose)
def montrer_avion_pose(icao24: str) -> None:
    """L'avion d'un lien partagé, qui n'est plus en vol : son dernier relevé."""
    avion = avion_du_globe(icao24)
    if avion is None:
        st.info("L'avion de ce lien n'a été vu par aucun relevé de ces derniers jours.")
        return
    st.info(
        "L'avion de ce lien n'est pas en vol au dernier relevé. Voici sa dernière "
        f"position connue, le {moment_lisible(avion['snapshot_at'])}."
    )
    render_aircraft_card(avion, None, False, cle="globe")


@st.dialog("Fiche de l'avion", width="large")
def montrer_fiche(avion, trajet, coherent, depart, contredit) -> None:
    render_aircraft_card(avion, trajet, coherent, depart=depart, contredit=contredit, cle="globe")


def render_ciel(en_vol: int, last_seen) -> None:
    """Le globe, avec ce que le visiteur lui a demande dans cette session :
    le timelapse des 24 heures, la fiche de l'avion qu'il suit."""
    # Le timelapse et la fiche sont des ajouts : s'ils echouent, le globe
    # reste, sans eux (le bouton des 24 h disparait, la fiche dit ce qu'elle
    # ne sait pas) plutot que de tomber avec eux.
    temps = None
    if st.session_state.get("ciel_temps"):
        try:
            temps = ciel.charge_temps(load(ciel.REQUETE_TEMPS))
        except Exception:  # noqa: BLE001 - un ajout ne doit pas emporter le globe
            logger.exception("Timelapse du globe indisponible")
            temps = ciel.charge_temps(pd.DataFrame())
    fiche = None
    complete = None
    suivi = ciel.icao_valide(st.session_state.get("ciel_suivi"))
    positions = load(ciel.REQUETE)
    lien = st.session_state.get("lien") or {}
    # Un lien survit au vol qu'il montrait : l'avion a pu se poser depuis.
    pose = None
    if suivi and suivi == lien.get("avion") and suivi not in set(positions["aircraft_icao24"]):
        pose, suivi = suivi, None
    st.session_state["lien_avion_pose"] = pose is not None
    if suivi:
        try:
            details = load(ciel.REQUETE_FICHE, (suivi, suivi))
            piste = load(ciel.REQUETE_PISTE, (suivi,))
        except Exception:  # noqa: BLE001 - idem
            logger.exception("Fiche du globe indisponible")
            details, piste = pd.DataFrame(), pd.DataFrame()
        fiche = ciel.fiche(suivi, details, piste)
        # La fiche complete : la meme que celle de la carte, en dialogue.
        # Son decollage et son arrivee s'affichent aussi dans le globe.
        try:
            avion = avion_du_globe(suivi)
            if avion:
                trajet, coherent, depart, contredit = vol_de(avion)
                complete = (avion, trajet, coherent, depart, contredit)
                fiche.update(ciel.horaires(lignes_horaires(avion, trajet, coherent, depart)))
        except Exception:  # noqa: BLE001 - idem
            logger.exception("Fiche complete du globe indisponible")
    heures = load(ciel.REQUETE_TEMPS_DISPO)
    indices = _couche(couches.REQUETE_CARBONE, couches.indices_carbone)
    _composant_ciel()(
        key="ciel",
        data=ciel.charge_utile(
            positions,
            en_vol,
            moment_lisible(last_seen),
            instant=last_seen.timestamp(),
            temps_dispo=bool(len(heures)) and int(heures["heures"].iloc[0]) >= 2,
            temps=temps,
            fiche=fiche,
            co2=couches.co2_par_avion(positions, indices) if indices else None,
            aeroports=_couche(couches.REQUETE_AEROPORTS, couches.charge_aeroports),
            routes=_couche(couches.REQUETE_ROUTES, couches.charge_routes),
            surligne=st.session_state.get("ciel_surligne"),
            lien={cle: lien[cle] for cle in ("avion", "cherche") if cle in lien} or None,
        ),
        on_temps_change=_ciel_demande_temps,
        on_suivi_change=_ciel_demande_suivi,
        on_complete_change=_demander_complete,
        on_surligne_efface_change=_ciel_efface_surligne,
    )
    # Un seul dialogue a la fois, et seulement quand on le demande : la fiche
    # complete ne couvre pas le globe a chaque clic sur un avion.
    demandee = st.session_state.pop("ciel_complete", False)
    if pose is not None:
        montrer_avion_pose(pose)
    elif complete is not None and demandee:
        montrer_fiche(*complete)


def _composant_ciel():
    return st.components.v2.component("ciel_rejoue", html=ciel.HTML, css=ciel.CSS, js=ciel.JS)
