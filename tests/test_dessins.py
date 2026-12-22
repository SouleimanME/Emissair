"""Les dessins calcules par le serveur : justes, et surs.

Ils partent dans une image (`data:image/svg+xml`), ou un script ne s'execute
pas. Les noms qu'ils portent viennent d'OpenFlights ou d'OurAirports : ils
doivent quand meme arriver echappes, sinon le dessin est illisible.
"""

from __future__ import annotations

import pandas as pd

from vues.carbone import extremes_carbone, groupes_de_flottes, titre_carbone

PIEGE = '<img src=x onerror="alert(1)">'


def _indice(*lignes):
    colonnes = ["airline_name", "aircraft_category", "vols", "indice_efficacite"]
    return pd.DataFrame(lignes, columns=colonnes)


def test_les_monocouloirs_sont_preferes_meme_moins_fournis():
    categorie, ici = extremes_carbone(
        _indice(
            ("Gourmande", "monocouloir", 300, 123.6),
            ("Sobre", "monocouloir", 400, 81.4),
            ("Geant", "gros_porteur", 5000, 70.0),
            ("Lourd", "gros_porteur", 5000, 130.0),
        )
    )
    assert categorie == "monocouloir"
    assert titre_carbone(ici).replace("\u00a0", " ") == (
        "Sobre émet 19 % de moins que la moyenne, Gourmande 24 % de plus"
    )


def test_sans_monocouloirs_la_categorie_la_plus_fournie():
    categorie, ici = extremes_carbone(
        _indice(
            ("A", "turbopropulseur", 300, 90.0),
            ("B", "turbopropulseur", 300, 110.0),
            ("D", "jet_regional", 900, 105.0),
            ("C", "jet_regional", 900, 95.0),
        )
    )
    assert categorie == "jet_regional"
    assert ici["airline_name"].tolist() == ["C", "D"]


def test_rien_a_comparer_rien_a_dire():
    assert extremes_carbone(_indice()) is None
    assert extremes_carbone(_indice(("Seule", "monocouloir", 400, 90.0))) is None


def test_un_nom_ne_peut_pas_injecter_de_html():
    titre = titre_carbone(
        _indice((PIEGE, "monocouloir", 400, 80.0), ("Normale", "monocouloir", 400, 120.0))
    )
    assert "<img" not in titre and "&lt;img" in titre


def test_l_ecart_d_une_famille_de_flottes_est_pondere_par_les_vols():
    ici = _indice(
        ("A", "monocouloir", 900, 110.0),
        ("B", "monocouloir", 100, 90.0),
        ("Seule", "monocouloir", 500, 80.0),
    ).assign(part_nouvelle_generation=[0.0, None, 0.9])
    [(nom, note, ecart)] = groupes_de_flottes(ici)
    assert nom == "Flotte ancienne" and "2 compagnies" in note
    assert round(ecart, 6) == 8.0, "une famille d'une seule compagnie n'est pas montree"
