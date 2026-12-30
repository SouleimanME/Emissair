"""Les gabarits : une ligne du référentiel, et les proportions qui s'en déduisent.

Le référentiel (`gabarits_avions.csv`) donne ce que publient les
constructeurs : longueur, envergure, hauteur, largeur du fuselage, flèche,
diamètre de la soufflante ou de l'hélice, et ce qui se voit (bouts d'aile,
empennage, pont, train). Le reste se déduit ici, par famille d'avions, de
proportions courantes : longueur du nez et du cône arrière, allongement et
effilement de l'aile, position de l'aile le long du fuselage, des moteurs
le long de l'aile. Ces proportions sont des moyennes de familles, pas des
plans de construction : la maquette est juste à l'échelle de l'avion, pas
au rivet près.
"""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

REFERENTIEL = (
    Path(__file__).resolve().parents[2] / "dbt" / "emissair" / "seeds" / "gabarits_avions.csv"
)
CODE = re.compile(r"[A-Z0-9]{3,4}")

BOUTS_D_AILE = ("aucun", "barriere", "sharklet", "ailette", "cimeterre", "rake", "courbe")
EMPENNAGES = ("classique", "t", "croix")
PONTS = ("simple", "bosse", "double")

#: Nacelles à fond aplati, pour loger sous une aile basse une soufflante plus
#: grande que prévu (737 Classic et Next Generation).
NACELLES_APLATIES = frozenset({"B733", "B734", "B735", "B736", "B737", "B738", "B739"})
#: Tuyères à chevrons, qui découpent en dents de scie la sortie du flux froid.
CHEVRONS = frozenset({"B38M", "B39M", "B788", "B789", "B78X", "B748"})


@dataclass(frozen=True)
class Gabarit:
    type: str
    nom: str
    longueur: float
    envergure: float
    hauteur: float
    largeur: float
    fleche: float
    aile: str
    bout_aile: str
    moteurs: int
    position_moteurs: str
    diametre_moteur: float
    pales: int
    empennage: str
    pont: str
    jambes: int
    roues: int
    roues_centre: int

    # -- Fuselage ------------------------------------------------------------

    @property
    def rayon(self) -> float:
        return self.largeur / 2

    @property
    def helice(self) -> bool:
        return self.pales > 0

    @property
    def gros(self) -> bool:
        return self.largeur > 4.5

    @property
    def hauteur_fuselage(self) -> float:
        """Un fuselage est un peu plus haut que large ; l'A380 bien plus."""
        return self.largeur * (1.18 if self.pont == "double" else 1.04)

    @property
    def nez(self) -> float:
        if self.helice:
            return 1.3 * self.largeur
        if self.position_moteurs == "arriere":
            return 1.65 * self.largeur
        return 1.45 * self.largeur

    @property
    def cone(self) -> float:
        if self.helice:
            return 2.6 * self.largeur
        if self.position_moteurs == "arriere":
            return 2.2 * self.largeur
        return (2.3 if self.gros else 2.55) * self.largeur

    # -- Aile ----------------------------------------------------------------

    @property
    def allongement(self) -> float:
        if self.helice:
            return 11.5
        return 7.8 if self.fleche >= 33 else 9.4

    @property
    def surface_alaire(self) -> float:
        return self.envergure**2 / self.allongement

    @property
    def cassure(self) -> float:
        """Fraction de la demi-envergure où le bord de fuite casse."""
        return 0.38 if self.helice else 0.33

    @property
    def effilement(self) -> float:
        """Corde du bout sur corde à la cassure."""
        return 0.55 if self.helice else 0.3

    @property
    def fleche_bord_attaque(self) -> float:
        return self.fleche + (1 if self.helice else 3.5)

    @property
    def fleche_bord_fuite_interieur(self) -> float:
        """L'aile des jets a un bord de fuite presque droit près du fuselage."""
        return self.fleche_bord_attaque if self.helice else 4.0

    @property
    def cordes(self) -> tuple[float, float, float]:
        """Cordes à l'axe, à la cassure et au bout, telles que l'aire soit tenue."""
        b2 = self.envergure / 2
        yk = self.cassure * b2
        delta = math.tan(math.radians(self.fleche_bord_attaque)) - math.tan(
            math.radians(self.fleche_bord_fuite_interieur)
        )
        lam = self.effilement
        ck = (self.surface_alaire / 2 - yk**2 * delta / 2) / (yk + (1 + lam) * (b2 - yk) / 2)
        return ck + yk * delta, ck, lam * ck

    @property
    def position_aile(self) -> float:
        """Distance du nez au quart de corde de l'emplanture, en fraction de longueur."""
        if self.helice:
            return 0.47
        if self.position_moteurs == "arriere":
            return 0.53
        return 0.42 if self.moteurs == 4 else 0.4

    @property
    def diedre(self) -> float:
        if self.aile == "haute":
            return 1.5
        if self.pont == "bosse":
            return 7.0
        return 6.0 if self.helice else 5.5

    @property
    def epaisseurs(self) -> tuple[float, float]:
        """Épaisseur relative du profil à l'emplanture et au bout."""
        return (0.18, 0.13) if self.helice else (0.15, 0.105)

    @property
    def moteurs_sur_l_aile(self) -> tuple[float, ...]:
        """Fractions de la demi-envergure où pendent les moteurs."""
        if self.position_moteurs != "aile":
            return ()
        if self.moteurs == 4:
            return (0.36, 0.64)
        return (0.3,) if self.helice else (0.34,)


def _ligne(brut: dict[str, str]) -> Gabarit:
    code = brut["type"].strip().upper()
    if not CODE.fullmatch(code):
        raise ValueError(f"code de type invalide : {code!r}")
    g = Gabarit(
        type=code,
        nom=brut["nom"].strip(),
        longueur=float(brut["longueur_m"]),
        envergure=float(brut["envergure_m"]),
        hauteur=float(brut["hauteur_m"]),
        largeur=float(brut["largeur_fuselage_m"]),
        fleche=float(brut["fleche_deg"]),
        aile=brut["aile"].strip(),
        bout_aile=brut["bout_aile"].strip(),
        moteurs=int(brut["moteurs"]),
        position_moteurs=brut["position_moteurs"].strip(),
        diametre_moteur=float(brut["diametre_moteur_m"]),
        pales=int(brut["pales"]),
        empennage=brut["empennage"].strip(),
        pont=brut["pont"].strip(),
        jambes=int(brut["jambes"]),
        roues=int(brut["roues"]),
        roues_centre=int(brut["roues_centre"]),
    )
    if not (
        10 <= g.longueur <= 90
        and 10 <= g.envergure <= 90
        and 3 <= g.hauteur <= 30
        and 1 <= g.largeur <= 8
        and g.aile in ("basse", "haute")
        and g.bout_aile in BOUTS_D_AILE
        and g.empennage in EMPENNAGES
        and g.pont in PONTS
        and g.moteurs in (2, 4)
        and g.position_moteurs in ("aile", "arriere")
        and g.jambes in (2, 3, 4)
        and g.roues in (2, 4, 6)
    ):
        raise ValueError(f"gabarit hors bornes : {code}")
    return g


@cache
def gabarits() -> dict[str, Gabarit]:
    """Tous les gabarits du référentiel, par code de type."""
    with REFERENTIEL.open(encoding="utf-8", newline="") as fichier:
        return {g.type: g for g in map(_ligne, csv.DictReader(fichier))}
