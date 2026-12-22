"""Ce qu'un visiteur lit : nombres français, noms échappés, causes en clair."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from copilote import sans_image
from emissair.edition import _prose
from emissair.edition import nom_du_modele as nom_de_claude
from emissair.photos import _de_la_source
from socle.texte import duree_lisible, insecables, nombre, pluriel, pourcent
from vues.dessins import Barre, cartes, classement, fiche, tableau
from vues.flotte import nom_du_modele
from vues.sante import cause_lisible

PIEGE = "<img src=x onerror=alert(1)>"


def test_les_nombres_se_lisent_en_francais():
    assert nombre(12345).replace("\u202f", "\u00a0") == "12\u00a0345"
    assert pluriel(1, "avion") == "1\u00a0avion"
    assert pluriel(2, "avion") == "2\u00a0avions"
    assert [duree_lisible(m) for m in (45, 60, 65, 125)] == ["45 min", "1 h", "1 h 05", "2 h 05"]


def test_une_part_infime_ne_se_lit_pas_zero():
    assert pourcent(0.0002).startswith("<")
    assert pourcent(0) == "0\u00a0%"
    assert pourcent(0.063) == "6,3\u00a0%"


def test_la_ponctuation_double_ne_passe_pas_seule_a_la_ligne():
    assert insecables("Pourquoi ? Voici : tout") == "Pourquoi\u00a0? Voici\u00a0: tout"
    assert _prose("13,4 % de 7 570 avions en 900 km") == (
        "13,4\u00a0% de 7\u00a0570\u00a0avions en 900\u00a0km"
    )


@pytest.mark.parametrize(
    "rendu",
    [
        classement([Barre(PIEGE, 1.0, PIEGE, note=PIEGE)], PIEGE),
        cartes((PIEGE, PIEGE, PIEGE)),
        fiche({PIEGE: PIEGE}),
        tableau((PIEGE,), [(PIEGE,)]),
        _prose(PIEGE),
    ],
    ids=["classement", "cartes", "fiche", "tableau", "prose"],
)
def test_un_nom_piege_reste_du_texte(rendu):
    assert "<img" not in rendu and "&lt;img" in rendu


def test_une_valeur_nulle_n_a_pas_de_barre():
    assert "<i>" not in classement([Barre("Lagos", 0, "0")], "Avions")


def test_une_reponse_du_copilote_n_appelle_aucune_image():
    rendu = sans_image(f"![pixel](https://ailleurs.example/x.png) {PIEGE}")
    assert "![" not in rendu and "<img" not in rendu


def test_seules_les_photos_de_planespotters_s_affichent():
    assert _de_la_source("https://t.plnspttrs.net/1.jpg")
    assert _de_la_source("https://www.planespotters.net/photo/1")
    for piege in (
        "http://t.plnspttrs.net/1.jpg",
        "https://evilplanespotters.net/1.jpg",
        "https://planespotters.net.example/1.jpg",
        "javascript:alert(1)",
        "",
        None,
    ):
        assert not _de_la_source(piege)


def test_les_modeles_ont_un_nom():
    assert nom_de_claude("claude-haiku-5-5") == "Claude Haiku 5.5"
    assert nom_de_claude("claude-opus-5") == "Claude Opus 5"
    assert nom_de_claude("autre") == "autre"


def test_une_cause_de_panne_se_lit_sans_connaitre_dbt():
    def cause(erreur, categorie="arrêté"):
        return cause_lisible({"erreurs": erreur, "exception": None, "categorie": categorie})

    assert cause("IO Error: failed to offload 2MB") == "Disque plein pendant la transformation"
    assert cause("not_null_fct_x : Got 17 results, configured to fail").endswith("(17\u00a0lignes)")
    assert cause(None) == "Contrôle en échec"
    assert cause(None, "échec") == "Cause non consignée"


def test_un_modele_d_avion_perd_la_raison_sociale():
    assert nom_du_modele("Boeing Company", "B738") == "Boeing B738"
    assert nom_du_modele(None, "C172") == "C172"


def test_la_base_ouverte_est_refaite_si_le_systeme_l_efface(tmp_path, monkeypatch):
    import donnees

    entrepot = tmp_path / "entrepot.duckdb"
    entrepot.touch()
    monkeypatch.setattr(donnees.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(
        donnees.ouvert, "construire_base", lambda _, cible: _creer(cible) and {"dim_airport": 1}
    )
    base, _ = donnees._base_du_moment(entrepot)
    ancienne = _creer(Path(base).with_name("ouvert-1.duckdb"))
    os.utime(ancienne, (0, 0))
    recente = _creer(Path(base).with_name("ouvert-2.duckdb"))
    Path(base).unlink()
    assert donnees._base_du_moment(entrepot)[0] == base
    assert Path(base).exists()
    assert recente.exists(), "une page encore ouverte peut la lire"
    assert not ancienne.exists()


def _creer(chemin):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.touch()
    return chemin
