"""Ce que le projet vérifie, et ce qu'il ne prétend pas."""

from __future__ import annotations

import streamlit as st

CONTROLES = """
<ul>
<li><b>Les clés</b> sont uniques et renseignées à chaque étape.</li>
<li><b>Les mesures</b> restent plausibles (altitude, vitesse, coordonnées). Une valeur aberrante
vient d'un capteur : elle est signalée, sans arrêter la chaîne.</li>
<li><b>Les liens</b> entre les tables aboutissent tous.</li>
<li><b>Les sources</b> sont fraîches : une alerte part si la collecte s'arrête.</li>
</ul>
<p>Un contrôle bloquant en échec arrête la publication. Le site garde alors les données d'avant.</p>
"""

LIMITES = """
<ul>
<li><b>Un relevé par heure.</b> Seuls le globe et la carte « en direct » vont plus vite.</li>
<li><b>Pas de trajectoires.</b> Entre deux relevés, un avion parcourt des centaines de
kilomètres que personne n'observe ici.</li>
<li><b>Pas un recensement.</b> Un avion que n'entend aucun récepteur n'existe pas dans ces
chiffres.</li>
</ul>
"""


def render_method() -> None:
    st.html(
        '<section class="paire">'
        f"<div><h2>Ce qui est vérifié à chaque passage</h2>{CONTROLES}</div>"
        f"<div><h2>Ce que ces chiffres ne disent pas</h2>{LIMITES}</div></section>"
    )
