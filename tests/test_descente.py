"""La descente : l'horizon, la carte des liaisons, la bande de parts, l'avion en fil de fer.

Ces dessins sont des images SVG dans un attribut HTML : un guillemet double les
couperait en deux, et la page n'en dirait rien.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

import pandas as pd
import pytest

import client
import hall
import horizon
from socle import theme
from vues import accueil, dessins, filaire, reseau
from vues.dessins import Barre

DEPOT = Path(__file__).parents[1]
SVG = "{http://www.w3.org/2000/svg}"


def _lire(adresse: str) -> ElementTree.Element:
    entete, corps = adresse.split(",", 1)
    assert entete.startswith("data:image/svg+xml")
    assert '"' not in adresse and "<" not in adresse
    return ElementTree.fromstring(unquote(corps))  # noqa: S314 - notre propre dessin


def _liaisons(**remplace) -> pd.DataFrame:
    paris = {"lat_a": 49.0, "lon_a": 2.55, "ville_a": "Paris"}
    lignes = [
        {**paris, "vols": 40, "lat_b": 40.64, "lon_b": -73.78, "ville_b": "New York"},
        {**paris, "vols": 10, "lat_b": 43.63, "lon_b": 1.37, "ville_b": "Toulouse"},
        {
            **{"lat_a": 35.55, "lon_a": 139.78, "ville_a": "Tokyo"},
            **{"vols": 5, "lat_b": 33.94, "lon_b": -118.41, "ville_b": "Los Angeles"},
        },
    ]
    return pd.DataFrame([{**li, **remplace} for li in lignes])


# -- L'horizon ------------------------------------------------------------------


def test_la_piste_est_un_dessin_valide():
    assert _lire(horizon.piste()).tag == f"{SVG}svg"


def test_chaque_page_finit_au_sol_et_mene_plus_loin():
    for page, (cible, _) in hall.SUITES.items():
        fin = hall.porte_suivante(page)
        assert 'class="suivante"' in fin
        assert f"Ouvrir {hall.PAGES[cible][1]}" in fin


# -- La carte des liaisons ------------------------------------------------------


def test_une_route_part_d_un_aeroport_et_arrive_a_l_autre():
    [trace] = reseau.grand_cercle((49.0, 2.55), (40.64, -73.78))
    for bout, (lat, lon) in ((trace[0], (49.0, 2.55)), (trace[-1], (40.64, -73.78))):
        assert bout == pytest.approx(reseau.projeter(lat, lon), abs=0.01)
    # Le plus court chemin entre Paris et New York passe plus au nord que les deux.
    assert min(y for _, y in trace) < reseau.projeter(50.5, 0)[1]


def test_une_route_du_pacifique_se_coupe_au_bord_de_la_carte():
    morceaux = reseau.grand_cercle((35.55, 139.78), (33.94, -118.41))
    assert len(morceaux) == 2
    for m in morceaux:
        assert max(abs(b[0] - a[0]) for a, b in zip(m, m[1:], strict=False)) < 100


def test_un_aller_sur_place_ne_se_trace_pas():
    assert reseau.grand_cercle((10.0, 10.0), (10.0, 10.0)) == []


def test_la_trame_pose_ses_points_sur_la_terre():
    points = {tuple(map(float, p)) for p in re.findall(r"M(\d+) (\d+)h0", reseau.trame())}
    assert len(points) > 2000

    def terre(lat, lon):
        x, y = reseau.projeter(lat, lon)
        return any(abs(x - a) < 14 and abs(y - b) < 14 for a, b in points)

    assert terre(47, 3) and terre(23, 10) and terre(-25, 134) and terre(40, -100)
    assert not terre(30, -45) and not terre(-30, 80) and not terre(0, -140)


def test_la_carte_des_liaisons_echappe_les_noms():
    page = reseau.reseau(_liaisons(ville_a="<script>x</script>"))
    assert "<script>" not in page and "&lt;script&gt;" in page
    [image] = re.findall(r'src="([^"]+)"', page)
    assert len(_lire(image).findall(f"{SVG}g/{SVG}path")) == 4


# -- La bande de parts ----------------------------------------------------------


def test_une_bande_coupe_cent_pour_cent():
    page = dessins.bande(
        [Barre("Boeing", 45, "45 %"), Barre("Airbus", 33, "33 %"), Barre("Vide", 0, "0 %")], "Parts"
    )
    parts = [int(n) for n in re.findall(r"--l:(\d+)", page)]
    assert parts == [577, 423], "une part nulle ne prend pas de place"
    assert "45 %" in page and "Boeing" in page and "Vide" not in page


def test_une_bande_echappe_ce_qu_elle_nomme():
    page = dessins.bande([Barre("<b>x", 1, "<i>")], '"><script>')
    assert "<script>" not in page and "&lt;b&gt;x" in page


# -- L'avion en fil de fer ------------------------------------------------------


def test_le_fil_de_fer_cache_ce_qui_est_derriere():
    adresse, hauteur = filaire.fil_de_fer("A20N")
    assert 300 < hauteur < 1200
    assert len(adresse) < 80_000, "l'accueil le charge a chaque visite"
    traces = [p.get("d") for p in _lire(adresse).iter(f"{SVG}path")]
    aretes = sum(
        len(s)
        for parts in filaire.calculer("A20N", "plan").maillage.traits.values()
        for _, s in parts
    )
    dessinees = sum(len(re.findall(r"-?\d+", d)) for d in traces) / 2
    assert dessinees < 0.75 * aretes, "toutes les aretes passent : rien n'est cache"


def test_la_file_d_approche_est_un_dessin_valide():
    assert len(_lire(filaire.file_d_approche()).findall(f"{SVG}g")) == 4


def test_l_accueil_se_lit_sans_ses_dessins_3d(monkeypatch):
    def panne(*_):
        raise OSError("atelier absent")

    monkeypatch.setattr(accueil, "fil_de_fer", panne)
    monkeypatch.setattr(accueil, "file_d_approche", panne)
    assert accueil._avion_du_hangar() == ""
    assert accueil._porte_du_relief()[1] == ""


# -- Un seul ciel ----------------------------------------------------------------


def test_le_site_n_a_qu_un_theme():
    """Deux thèmes laisseraient le système du visiteur choisir : le ciel virerait au blanc."""
    reglages = tomllib.loads((DEPOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert reglages["theme"]["base"] == "dark"
    assert not {"light", "dark"} & set(reglages["theme"])


@pytest.mark.parametrize("feuille", [*theme.FEUILLES, "globe.css"])
def test_les_feuilles_ne_citent_que_des_variables_definies(feuille):
    """Une variable oubliée ne casse rien de visible : la règle est ignorée en silence."""
    tout = theme._feuille_de_style() + client.lire("globe.css")
    definies = set(re.findall(r"(--[\w-]+)\s*:", tout))
    dessins_py = "".join(p.read_text(encoding="utf-8") for p in (DEPOT / "dashboard").rglob("*.py"))
    definies |= set(re.findall(r"(--[\w-]+):", dessins_py))
    definies |= set(re.findall(r"setProperty\('(--[\w-]+)'", client.lire("hall.js")))
    sans_repli = set(re.findall(r"var\((--[\w-]+)\)", client.lire(feuille)))
    assert sans_repli <= definies, sans_repli - definies


def test_la_barre_revient_au_clavier():
    """Elle s'efface en descendant : un lien visé au clavier doit la ramener."""
    css = client.lire("hall.css")
    assert "html[data-descend] .enseigne:not(:has(:focus-visible))" in css


@pytest.mark.parametrize("feuille", [*theme.FEUILLES, "globe.css"])
def test_aucun_has_dans_un_has(feuille):
    """Le navigateur refuse `:has()` dans `:has()` et jette toute la règle, sans rien dire."""
    css = re.sub(r"/\*.*?\*/", "", client.lire(feuille), flags=re.S)
    for debut in (m.end() for m in re.finditer(r":has\(", css)):
        profondeur, fin = 1, debut
        while profondeur:
            profondeur += {"(": 1, ")": -1}.get(css[fin], 0)
            fin += 1
        assert ":has(" not in css[debut:fin], css[debut - 60 : fin]
