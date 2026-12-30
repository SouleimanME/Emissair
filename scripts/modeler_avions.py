"""Modelise les avions de la page Relief, en code, et les ecrit en glTF binaire.

POURQUOI. Un nuage de points ne dit ni ou va un avion ni ce qu'il est. Ces
maquettes donnent a chaque avion sa silhouette, son cap et sa pente. Elles sont
calculees ici plutot que telechargees : aucune licence a suivre, et chaque cote
se relit (les proportions viennent des fiches publiees des constructeurs).

Quatre gabarits, un par categorie de `types_avions.csv` :
  * monocouloir : A320, reacteurs sous les ailes ;
  * gros porteur : A350, plus long, aile plus fleche ;
  * jet regional : CRJ, reacteurs a l'arriere, empennage en T ;
  * turbopropulseur : ATR 72, aile haute et droite, helices.

Les coordonnees sont en metres, origine au centre de gravite, selon la
convention glTF : +Z vers l'avant, +Y vers le haut, +X vers la gauche.

Usage :
    python scripts/modeler_avions.py
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field
from pathlib import Path

DOSSIER = Path(__file__).resolve().parents[1] / "dashboard" / "static" / "modeles"

#: Profil d'aile, (corde, epaisseur) en fractions de corde : bord d'attaque
#: arrondi, extrados bombe, bord de fuite fin. Parcouru extrados puis intrados.
PROFIL = [
    (0.0, 0.0),
    (0.03, 0.045),
    (0.12, 0.07),
    (0.3, 0.075),
    (0.6, 0.05),
    (1.0, 0.004),
    (1.0, -0.004),
    (0.6, -0.025),
    (0.3, -0.04),
    (0.12, -0.04),
    (0.03, -0.028),
]

#: Teintes des deux materiaux. La carlingue est claire pour prendre la couleur
#: que la page lui donne ; les details restent plus sombres sous cette teinte.
CARLINGUE = (0.93, 0.94, 0.95, 1.0)
DETAILS = (0.42, 0.45, 0.5, 1.0)


@dataclass(frozen=True)
class Aile:
    """Une surface portante, en metres, vue depuis sa racine."""

    #: Position du bord d'attaque a la racine : (avant, cote, haut).
    racine: tuple[float, float, float]
    corde_racine: float
    corde_bout: float
    #: Demi-envergure, ou hauteur pour une derive.
    longueur: float
    fleche_deg: float
    diedre_deg: float = 0.0
    #: Une derive se dresse vers le haut au lieu de s'etendre sur les cotes.
    verticale: bool = False


@dataclass(frozen=True)
class Nacelle:
    """Un fuseau de reacteur ou de turbopropulseur, et son eventuelle helice."""

    #: Centre de l'entree d'air : (avant, cote, haut). Doublee de l'autre cote.
    entree: tuple[float, float, float]
    longueur: float
    rayon: float
    helice: float = 0.0


@dataclass(frozen=True)
class Gabarit:
    longueur: float
    rayon: float
    ailes: tuple[Aile, ...]
    nacelles: tuple[Nacelle, ...] = field(default_factory=tuple)


def _a320() -> Gabarit:
    longueur, rayon = 37.6, 1.98
    return Gabarit(
        longueur,
        rayon,
        (
            Aile((3.6, 1.6, -1.2), 6.6, 1.6, 16.3, 27, 5.5),
            Aile((-13.6, 0.8, 0.6), 3.6, 1.3, 5.6, 32, 6),
            Aile((-11.6, 0, 1.4), 5.8, 1.7, 6.0, 38, verticale=True),
        ),
        (Nacelle((5.1, 5.75, -2.1), 4.4, 1.05),),
    )


def _a350() -> Gabarit:
    longueur, rayon = 66.8, 2.98
    return Gabarit(
        longueur,
        rayon,
        (
            Aile((7.5, 2.6, -1.8), 12.5, 2.6, 29.5, 31, 5),
            Aile((-24.5, 1.2, 0.8), 6.0, 2.0, 9.8, 34, 6),
            Aile((-21.0, 0, 2.2), 9.5, 2.8, 9.4, 40, verticale=True),
        ),
        (Nacelle((9.5, 9.6, -3.0), 7.0, 1.7),),
    )


def _crj() -> Gabarit:
    longueur, rayon = 36.2, 1.35
    return Gabarit(
        longueur,
        rayon,
        (
            Aile((1.5, 1.1, -0.8), 4.8, 1.2, 11.6, 26, 3.5),
            # Empennage en T : le stabilisateur est en haut de la derive.
            Aile((-15.8, 0.3, 5.6), 2.8, 1.2, 4.2, 30, 0),
            Aile((-12.6, 0, 1.0), 4.6, 2.8, 4.6, 40, verticale=True),
        ),
        (Nacelle((-8.8, 2.4, 0.8), 4.0, 0.75),),
    )


def _atr72() -> Gabarit:
    longueur, rayon = 27.2, 1.4
    return Gabarit(
        longueur,
        rayon,
        (
            # Aile haute et presque droite.
            Aile((2.2, 1.0, 1.25), 2.6, 1.4, 12.5, 3, 1.5),
            Aile((-11.8, 0.2, 5.0), 2.2, 1.1, 3.6, 12, 0),
            Aile((-9.2, 0, 1.0), 4.4, 2.4, 4.3, 30, verticale=True),
        ),
        (Nacelle((3.6, 4.1, 0.6), 5.0, 0.6, helice=1.95),),
    )


GABARITS = {
    "monocouloir": _a320(),
    "gros_porteur": _a350(),
    "jet_regional": _crj(),
    "turbopropulseur": _atr72(),
}


class Maillage:
    """Des triangles par materiau, normales comprises."""

    def __init__(self) -> None:
        self.parts: dict[str, tuple[list, list, list]] = {
            "carlingue": ([], [], []),
            "details": ([], [], []),
        }
        self.connus: dict[str, dict] = {}

    def triangle(self, materiau: str, a, b, c, normales=None) -> None:
        positions, normes, indices = self.parts[materiau]
        if normales is None:
            n = _normer(_vectoriel(_moins(b, a), _moins(c, a)))
            normales = (n, n, n)
        # Un sommet deja vu, a la meme normale, est reutilise : la surface
        # lisse du fuselage pese ainsi bien moins.
        connus = self.connus.setdefault(materiau, {})
        for point, normale in zip((a, b, c), normales, strict=True):
            cle = (_arrondi(point), _arrondi(normale))
            if cle not in connus:
                connus[cle] = len(positions)
                positions.append(cle[0])
                normes.append(cle[1])
            indices.append(connus[cle])

    def tourne_dehors(self, materiau: str, a, b, c, centre) -> None:
        """Un triangle plat, retourne s'il regarde vers `centre`."""
        n = _vectoriel(_moins(b, a), _moins(c, a))
        milieu = tuple((a[i] + b[i] + c[i]) / 3 for i in range(3))
        if _scalaire(n, _moins(milieu, centre)) < 0:
            b, c = c, b
        self.triangle(materiau, a, b, c)


def _arrondi(v):
    return (round(v[0], 4), round(v[1], 4), round(v[2], 4))


def _moins(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vectoriel(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _scalaire(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _normer(v):
    n = math.sqrt(_scalaire(v, v)) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def _gltf(avant: float, cote: float, haut: float) -> tuple[float, float, float]:
    """(avant, gauche, haut) vers la convention glTF (X gauche, Y haut, Z avant)."""
    return (cote, haut, avant)


def fuseau(maillage: Maillage, materiau: str, sections: list, segments: int = 20) -> None:
    """Une surface de revolution : sections (avant, haut du centre, rayon), de l'avant vers l'arriere."""
    anneaux = []
    for i, (x, cz, r) in enumerate(sections):
        precedent = sections[max(i - 1, 0)]
        suivant = sections[min(i + 1, len(sections) - 1)]
        pente = (suivant[2] - precedent[2]) / ((precedent[0] - suivant[0]) or 1.0)
        anneau = []
        for j in range(segments):
            t = 2 * math.pi * j / segments
            point = _gltf(x, r * math.sin(t), cz + r * math.cos(t))
            normale = _normer(_gltf(pente, math.sin(t), math.cos(t)))
            anneau.append((point, normale))
        anneaux.append(anneau)
    for i in range(len(anneaux) - 1):
        for j in range(segments):
            k = (j + 1) % segments
            a, b = anneaux[i][j], anneaux[i][k]
            c, d = anneaux[i + 1][j], anneaux[i + 1][k]
            # De l'avant vers l'arriere, puis dans le sens des angles : vers l'exterieur.
            maillage.triangle(materiau, a[0], b[0], c[0], (a[1], b[1], c[1]))
            maillage.triangle(materiau, b[0], d[0], c[0], (b[1], d[1], c[1]))


def fuselage(maillage: Maillage, longueur: float, rayon: float) -> None:
    """Nez arrondi, tronc cylindrique, cone arriere releve vers la derive."""
    nez, queue = 0.45 * longueur, -0.55 * longueur
    sections = []
    for i in range(9):
        t = i / 8
        x = nez - t * 0.13 * longueur
        sections.append(
            (x, -0.18 * rayon * (1 - t), rayon * max(math.sqrt(1 - (1 - t) ** 2), 0.02))
        )
    debut_cone = queue + 0.32 * longueur
    sections.append((debut_cone + 0.1 * longueur, 0.0, rayon))
    for i in range(1, 11):
        t = i / 10
        x = debut_cone - t * (debut_cone - queue)
        sections.append((x, 0.55 * rayon * t**1.4, rayon * (1 - 0.86 * t**1.3)))
    sections.append((queue - 0.01, 0.55 * rayon, 0.02))
    fuseau(maillage, "carlingue", sections, 24)


def aile(maillage: Maillage, surface: Aile, materiau: str = "carlingue") -> None:
    """Une aile et sa symetrique, ou une derive, en profil extrude."""
    x0, y0, z0 = surface.racine
    fleche = math.tan(math.radians(surface.fleche_deg))
    diedre = math.tan(math.radians(surface.diedre_deg))
    for signe in (1,) if surface.verticale else (1, -1):

        def point(u: float, v: float, s: float, signe: int = signe) -> tuple:
            corde = surface.corde_racine + s * (surface.corde_bout - surface.corde_racine)
            avant = x0 - s * surface.longueur * fleche - u * corde
            if surface.verticale:
                return _gltf(avant, v * corde, z0 + s * surface.longueur)
            cote = signe * (y0 + s * surface.longueur)
            return _gltf(avant, cote, z0 + s * surface.longueur * diedre + v * corde)

        racine = [point(u, v, 0) for u, v in PROFIL]
        bout = [point(u, v, 1) for u, v in PROFIL]
        centre_racine = point(0.4, 0, 0)
        centre_bout = point(0.4, 0, 1)
        n = len(PROFIL)
        for k in range(n):
            m = (k + 1) % n
            centre = tuple((centre_racine[i] + centre_bout[i]) / 2 for i in range(3))
            maillage.tourne_dehors(materiau, racine[k], racine[m], bout[k], centre)
            maillage.tourne_dehors(materiau, racine[m], bout[m], bout[k], centre)
        # Le saumon ferme le bout ; la racine se cache dans le fuselage.
        dehors = tuple(2 * centre_bout[i] - centre_racine[i] for i in range(3))
        for k in range(1, n - 1):
            a, b, c = bout[0], bout[k], bout[k + 1]
            n_ = _vectoriel(_moins(b, a), _moins(c, a))
            if _scalaire(n_, _moins(dehors, centre_bout)) < 0:
                b, c = c, b
            maillage.triangle(materiau, a, b, c)


def nacelle(maillage: Maillage, moteur: Nacelle) -> None:
    x, y, z = moteur.entree
    for signe in (1, -1):
        sections = [
            (x, z, moteur.rayon * 0.82),
            (x - 0.04 * moteur.longueur, z, moteur.rayon),
            (x - 0.5 * moteur.longueur, z, moteur.rayon * 0.96),
            (x - moteur.longueur, z, moteur.rayon * 0.55),
            (x - moteur.longueur - 0.01, z, 0.02),
        ]
        decale = Maillage()
        fuseau(decale, "details", sections, 16)
        positions, normales, indices = decale.parts["details"]
        for i in range(0, len(indices), 3):
            sommets = indices[i : i + 3]
            tri = [(positions[k][0] + signe * y, positions[k][1], positions[k][2]) for k in sommets]
            maillage.triangle("details", *tri, tuple(normales[k] for k in sommets))
        if moteur.helice:
            # Le disque balaye par l'helice, devant l'entree d'air.
            segments = 18
            centre = _gltf(x + 0.3, signe * y, z)
            for j in range(segments):
                t0 = 2 * math.pi * j / segments
                t1 = 2 * math.pi * (j + 1) / segments
                a = _gltf(
                    x + 0.3,
                    signe * y + moteur.helice * math.sin(t0),
                    z + moteur.helice * math.cos(t0),
                )
                b = _gltf(
                    x + 0.3,
                    signe * y + moteur.helice * math.sin(t1),
                    z + moteur.helice * math.cos(t1),
                )
                maillage.triangle("details", centre, a, b, ((0, 0, 1),) * 3)


def modeler(gabarit: Gabarit) -> Maillage:
    maillage = Maillage()
    fuselage(maillage, gabarit.longueur, gabarit.rayon)
    for surface in gabarit.ailes:
        aile(maillage, surface)
    for moteur in gabarit.nacelles:
        nacelle(maillage, moteur)
    return maillage


def glb(maillage: Maillage) -> bytes:
    """Le maillage en glTF binaire : un noeud, une primitive par materiau."""
    binaire = bytearray()
    vues, accesseurs, primitives = [], [], []
    materiaux = []
    for nom, teinte in (("carlingue", CARLINGUE), ("details", DETAILS)):
        positions, normales, indices = maillage.parts[nom]
        if not positions:
            continue
        debut = len(binaire)
        for p in positions:
            binaire += struct.pack("<3f", *p)
        vues.append(
            {"buffer": 0, "byteOffset": debut, "byteLength": len(binaire) - debut, "target": 34962}
        )
        bornes = [[round(f(p[i] for p in positions), 4) for i in range(3)] for f in (min, max)]
        accesseurs.append(
            {
                "bufferView": len(vues) - 1,
                "componentType": 5126,
                "count": len(positions),
                "type": "VEC3",
                "min": bornes[0],
                "max": bornes[1],
            }
        )
        debut = len(binaire)
        for n in normales:
            binaire += struct.pack("<3f", *n)
        vues.append(
            {"buffer": 0, "byteOffset": debut, "byteLength": len(binaire) - debut, "target": 34962}
        )
        accesseurs.append(
            {
                "bufferView": len(vues) - 1,
                "componentType": 5126,
                "count": len(normales),
                "type": "VEC3",
            }
        )
        debut = len(binaire)
        for i in indices:
            binaire += struct.pack("<I", i)
        vues.append(
            {"buffer": 0, "byteOffset": debut, "byteLength": len(binaire) - debut, "target": 34963}
        )
        accesseurs.append(
            {
                "bufferView": len(vues) - 1,
                "componentType": 5125,
                "count": len(indices),
                "type": "SCALAR",
            }
        )
        materiaux.append(
            {
                "name": nom,
                "doubleSided": True,
                "pbrMetallicRoughness": {
                    "baseColorFactor": list(teinte),
                    "metallicFactor": 0.1,
                    "roughnessFactor": 0.55,
                },
            }
        )
        n = len(accesseurs)
        primitives.append(
            {
                "attributes": {"POSITION": n - 3, "NORMAL": n - 2},
                "indices": n - 1,
                "material": len(materiaux) - 1,
            }
        )
    document = {
        "asset": {"version": "2.0", "generator": "Emissair, scripts/modeler_avions.py"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": primitives}],
        "materials": materiaux,
        "buffers": [{"byteLength": len(binaire)}],
        "bufferViews": vues,
        "accessors": accesseurs,
    }
    texte = json.dumps(document, separators=(",", ":"), sort_keys=True).encode()
    texte += b" " * (-len(texte) % 4)
    binaire += b"\0" * (-len(binaire) % 4)
    total = 12 + 8 + len(texte) + 8 + len(binaire)
    return (
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<I4s", len(texte), b"JSON")
        + texte
        + struct.pack("<I4s", len(binaire), b"BIN\0")
        + bytes(binaire)
    )


def main() -> int:
    DOSSIER.mkdir(parents=True, exist_ok=True)
    for nom, gabarit in GABARITS.items():
        contenu = glb(modeler(gabarit))
        (DOSSIER / f"{nom}.glb").write_bytes(contenu)
        print(f"{nom}.glb : {len(contenu) // 1024} Ko")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
