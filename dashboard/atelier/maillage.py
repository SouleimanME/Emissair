"""Le maillage d'une maquette : des faces, des arêtes, et leur écriture en glTF binaire.

Repère : x vers l'avant, y vers la gauche, z vers le haut, en mètres. Il
devient celui de glTF à l'écriture (X à gauche, Y en haut, Z en avant).

Les surfaces se construisent presque toutes en nappes : une grille de
points (sections successives × points de chaque section). Une nappe donne
ses triangles, ses normales lissées et, pour le rendu « plan », ses arêtes :
une section sur `pas_i`, une génératrice sur `pas_j`. Les arêtes sont
décalées de quelques centimètres vers l'extérieur, sans quoi la surface les
masquerait une fois sur deux (même profondeur, même pixel).
"""

from __future__ import annotations

import json
import struct
from collections import defaultdict

import numpy as np

#: Rendu « plan » : faces mates du bleu du fond, arêtes couleur papier.
#: Rendu « maquette » : un avion blanc, éclairé. Couleurs linéaires (glTF).
MATIERES = {
    "plan": {
        "coque": ((0.016, 0.040, 0.068), False),
        "vitrage": ((0.004, 0.008, 0.014), False),
        "metal": ((0.010, 0.026, 0.046), False),
        "trait": ((0.36, 0.34, 0.28), False),
        "contour": ((0.86, 0.80, 0.64), False),
    },
    "maquette": {
        "coque": ((0.86, 0.87, 0.88), True),
        "vitrage": ((0.04, 0.05, 0.07), True),
        "metal": ((0.42, 0.45, 0.49), True),
    },
}


def normaliser(v: np.ndarray) -> np.ndarray:
    """Des vecteurs unitaires ; un vecteur nul (une pointe) prend la verticale."""
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    unitaires = np.divide(v, n, out=np.zeros_like(v), where=n > 1e-12)
    unitaires[(n <= 1e-12)[..., 0]] = (0.0, 0.0, 1.0)
    return unitaires


def normales_de_nappe(G: np.ndarray, ferme: bool) -> np.ndarray:
    """Normales d'une grille (ni, nj, 3), tournées vers l'extérieur de chaque section."""
    dj = np.roll(G, -1, axis=1) - np.roll(G, 1, axis=1) if ferme else np.gradient(G, axis=1)
    di = np.gradient(G, axis=0) if len(G) > 1 else np.zeros_like(G)
    n = normaliser(np.cross(di, dj))
    # Une section dégénérée (une pointe) n'a pas de sens : on y reprend sa voisine.
    vide = np.linalg.norm(n, axis=-1) < 0.5
    if vide.any():
        for i in np.where(vide.all(axis=1))[0]:
            voisin = i + 1 if i + 1 < len(G) else i - 1
            n[i] = n[voisin]
    centre = G.mean(axis=1, keepdims=True)
    dedans = np.einsum("ijk,ijk->ij", n, G - centre) < 0
    n[dedans] *= -1
    return n


def normales_de(P: np.ndarray, T: np.ndarray) -> np.ndarray:
    """Normales lissées d'un maillage quelconque, pondérées par l'aire des faces."""
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    f = np.cross(b - a, c - a)
    n = np.zeros_like(P)
    for k in range(3):
        np.add.at(n, T[:, k], f)
    return normaliser(n)


def triangles_de_grille(ni: int, nj: int, ferme: bool) -> np.ndarray:
    j_max = nj if ferme else nj - 1
    i, j = np.meshgrid(np.arange(ni - 1), np.arange(j_max), indexing="ij")
    a = i * nj + j
    b = i * nj + (j + 1) % nj
    c = a + nj
    d = b + nj
    return np.concatenate(
        [np.stack([a, c, b], -1).reshape(-1, 3), np.stack([b, c, d], -1).reshape(-1, 3)]
    )


def miroir(P: np.ndarray) -> np.ndarray:
    """Le symétrique gauche-droite."""
    return P * np.array([1.0, -1.0, 1.0])


class Maillage:
    """Les faces et les arêtes d'une maquette, rangées par matière."""

    def __init__(self, rendu: str = "plan"):
        if rendu not in MATIERES:
            raise ValueError(rendu)
        self.rendu = rendu
        self.faces: dict[str, list] = defaultdict(list)
        self.traits: dict[str, list] = defaultdict(list)

    @property
    def plan(self) -> bool:
        return self.rendu == "plan"

    def surface(self, P, T, matiere: str = "coque", normales=None) -> None:
        P = np.asarray(P, dtype=float)
        T = np.asarray(T, dtype=np.int64).reshape(-1, 3)
        if len(T) == 0:
            return
        if normales is None and not self.plan:
            normales = normales_de(P, T)
        self.faces[matiere].append((P, T, normales))

    def lignes(self, P, S, matiere: str = "trait") -> None:
        if not self.plan:
            return
        P = np.asarray(P, dtype=float)
        S = np.asarray(S, dtype=np.int64).reshape(-1, 2)
        if len(S):
            self.traits[matiere].append((P, S))

    def polyligne(self, P, ferme: bool = False, matiere: str = "contour") -> None:
        """Une ligne brisée, éventuellement fermée."""
        n = len(P)
        S = [(k, k + 1) for k in range(n - 1)] + ([(n - 1, 0)] if ferme and n > 2 else [])
        self.lignes(P, S, matiere)

    def nappe(
        self,
        G,
        *,
        ferme: bool = True,
        matiere: str = "coque",
        pas_i: int = 1,
        pas_j: int = 1,
        decalage: float = 0.02,
        trait: str = "trait",
    ) -> np.ndarray:
        """Une surface en grille, ses normales, et ses arêtes au rendu « plan »."""
        G = np.asarray(G, dtype=float)
        ni, nj, _ = G.shape
        N = normales_de_nappe(G, ferme)
        self.surface(
            G.reshape(-1, 3),
            triangles_de_grille(ni, nj, ferme),
            matiere,
            None if self.plan else N.reshape(-1, 3),
        )
        if self.plan and (pas_i or pas_j):
            self.quadrillage(G + decalage * N, ferme, pas_i, pas_j, trait)
        return N

    def quadrillage(self, G, ferme: bool, pas_i: int, pas_j: int, matiere: str) -> None:
        ni, nj, _ = G.shape
        P = G.reshape(-1, 3)
        S = []
        if pas_i:
            rangs = sorted(set(range(0, ni, pas_i)) | {ni - 1})
            j_max = nj if ferme else nj - 1
            for i in rangs:
                S += [(i * nj + j, i * nj + (j + 1) % nj) for j in range(j_max)]
        if pas_j:
            colonnes = range(0, nj, pas_j) if ferme else sorted(set(range(0, nj, pas_j)) | {nj - 1})
            for j in colonnes:
                S += [(i * nj + j, (i + 1) * nj + j) for i in range(ni - 1)]
        self.lignes(P, S, matiere)

    def couvercle(self, anneau, pointe, matiere: str = "coque") -> None:
        """Ferme une section par un éventail vers un point."""
        anneau = np.asarray(anneau, dtype=float)
        n = len(anneau)
        P = np.vstack([anneau, np.asarray(pointe, dtype=float)[None]])
        T = [(k, (k + 1) % n, n) for k in range(n)]
        self.surface(P, T, matiere)

    def compte(self) -> tuple[int, int]:
        """Sommets et arêtes, pour les tests et le budget de poids."""
        sommets = sum(len(P) for parts in self.faces.values() for P, _, _ in parts)
        aretes = sum(len(S) for parts in self.traits.values() for _, S in parts)
        return sommets, aretes


# -- glTF binaire --------------------------------------------------------------


def _vers_gltf(P: np.ndarray) -> np.ndarray:
    """(avant, gauche, haut) -> (X gauche, Y haut, Z avant)."""
    return np.ascontiguousarray(P[:, [1, 2, 0]], dtype="<f4")


def _fusion(parts: list, largeur: int) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    positions, indices, normales = [], [], []
    decale = 0
    for part in parts:
        P, I = part[0], part[1]
        positions.append(P)
        indices.append(I + decale)
        if largeur == 3 and part[2] is not None:
            normales.append(part[2])
        decale += len(P)
    P = np.vstack(positions)
    I = np.vstack(indices).reshape(-1)
    N = np.vstack(normales) if normales and len(normales) == len(parts) else None
    return P, I, N


class _Ecrivain:
    """Accumule tampons, accesseurs, matières et primitives d'un fichier glTF."""

    def __init__(self, rendu: str):
        self.table = MATIERES[rendu]
        self.binaire = bytearray()
        self.vues: list[dict] = []
        self.accesseurs: list[dict] = []
        self.primitives: list[dict] = []
        self.matieres: list[dict] = []

    def _aligner(self) -> None:
        self.binaire.extend(b"\0" * (-len(self.binaire) % 4))

    def tampon(self, donnees: bytes, cible: int) -> int:
        self._aligner()
        self.vues.append(
            {
                "buffer": 0,
                "byteOffset": len(self.binaire),
                "byteLength": len(donnees),
                "target": cible,
            }
        )
        self.binaire.extend(donnees)
        return len(self.vues) - 1

    def accesseur(self, donnees: np.ndarray, cible: int, **champs) -> int:
        champs["bufferView"] = self.tampon(donnees.tobytes(), cible)
        self.accesseurs.append(champs)
        return len(self.accesseurs) - 1

    def matiere(self, nom: str) -> int:
        couleur, eclairee = self.table[nom]
        m = {
            "name": nom,
            "pbrMetallicRoughness": {
                "baseColorFactor": [*couleur, 1.0],
                "metallicFactor": 0.35 if nom == "metal" else 0.05,
                "roughnessFactor": 0.45,
            },
            "doubleSided": True,
        }
        if not eclairee:
            m["extensions"] = {"KHR_materials_unlit": {}}
        self.matieres.append(m)
        return len(self.matieres) - 1

    def primitive(self, nom: str, parts: list, mode: int) -> None:
        P, I, N = _fusion(parts, 3 if mode == 4 else 2)
        P = _vers_gltf(P)
        attributs = {
            "POSITION": self.accesseur(
                P,
                34962,
                componentType=5126,
                count=len(P),
                type="VEC3",
                min=P.min(axis=0).round(4).tolist(),
                max=P.max(axis=0).round(4).tolist(),
            )
        }
        if N is not None:
            attributs["NORMAL"] = self.accesseur(
                _vers_gltf(N), 34962, componentType=5126, count=len(N), type="VEC3"
            )
        court = len(P) <= 65535
        indices = self.accesseur(
            I.astype("<u2" if court else "<u4"),
            34963,
            componentType=5123 if court else 5125,
            count=len(I),
            type="SCALAR",
        )
        self.primitives.append(
            {
                "attributes": attributs,
                "indices": indices,
                "material": self.matiere(nom),
                "mode": mode,
            }
        )

    def octets(self) -> bytes:
        self._aligner()
        document = {
            "asset": {"version": "2.0", "generator": "Émissair, atelier"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": self.primitives}],
            "materials": self.matieres,
            "accessors": self.accesseurs,
            "bufferViews": self.vues,
            "buffers": [{"byteLength": len(self.binaire)}],
        }
        if any("extensions" in m for m in self.matieres):
            document["extensionsUsed"] = ["KHR_materials_unlit"]
        texte = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        texte += b" " * (-len(texte) % 4)
        total = 12 + 8 + len(texte) + 8 + len(self.binaire)
        return b"".join(
            [
                struct.pack("<4sII", b"glTF", 2, total),
                struct.pack("<I4s", len(texte), b"JSON"),
                texte,
                struct.pack("<I4s", len(self.binaire), b"BIN\0"),
                bytes(self.binaire),
            ]
        )


def glb(maillage: Maillage) -> bytes:
    """Le maillage en un fichier glTF 2.0 binaire : un nœud, une primitive par matière."""
    ecrivain = _Ecrivain(maillage.rendu)
    for nom in ecrivain.table:
        if maillage.faces.get(nom):
            ecrivain.primitive(nom, maillage.faces[nom], 4)
    for nom in ecrivain.table:
        if maillage.traits.get(nom):
            ecrivain.primitive(nom, maillage.traits[nom], 1)
    return ecrivain.octets()
