"""Grille de fiabilité (étape 1, palier B, tâche B4 ; cahier rev 84, « Règles de fiabilité »).

grille-v1.json reprend les 22 lignes du tableau du cahier. Pour chaque ligne :
  - les sept colonnes du cahier, mot pour mot (`texte`), recopiées par script depuis l'export
    figé tests/fixtures/cahier-rev84-grille.json, dont l'empreinte est inscrite dans la grille ;
  - ce qui est interprété, et seulement cela : l'identifiant rattaché (validé le 10 décembre),
    les seuils lus dans le texte (`minimums`, `width`, `diversity`), un code pour chaque
    condition « Refus si » et pour chaque remarque qui change le statut ou le niveau
    (`conditions`, effet : refus, plafond_F, anecdotique ou exploratoire), les renvois
    (« Comme le taux de victoire » : `refusal_ref`), la méthode exigée (`method_required` : BY
    pour les lignes 12 et 18, décision A8) et la règle des 25 % (`concentration_25`, décision
    A4 : lignes qui ont explicitement un critère de diversité, y compris par renvoi).
  - le statut de la ligne : publiable, exploratoire (remarque « Exploratoire… ») ou contrôle
    (ligne 17, « Classement des archétypes », ligne de contrôle documentaire sans identifiant).
Les seuils sont ceux du cahier, provisoires selon C5. Les nombres décimaux restent des textes
(« 0,60 ») pour une lecture exacte. Ce module lit la grille ; il ne la modifie jamais.
"""
import hashlib
import json
import os
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
GRID_PATH = os.path.join(HERE, "grille-v1.json")
LEVEL_KEYS = ("F", "M", "B")


class GridError(ValueError):
    pass


def file_sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def number(v):
    """Seuil exact : entier, ou texte décimal français (« 0,60 ») -> Fraction."""
    if isinstance(v, bool):
        raise GridError("seuil booléen")
    if isinstance(v, int):
        return Fraction(v)
    if isinstance(v, str):
        return Fraction(v.replace(",", "."))
    raise GridError(f"seuil illisible : {v!r}")


class Grid:
    def __init__(self, path=GRID_PATH):
        with open(path, encoding="utf-8") as f:
            self.data = json.load(f)
        self.sha256 = file_sha256(path)
        self.rows = {r["n"]: r for r in self.data["rows"]}
        if sorted(self.rows) != list(range(1, 23)):
            raise GridError("la grille doit compter les 22 lignes du cahier")
        self.by_id = {}
        for r in self.data["rows"]:
            if r["id"]:
                if r["id"] in self.by_id:
                    raise GridError(f"identifiant rattaché à deux lignes : {r['id']}")
                self.by_id[r["id"]] = r

    def row_for(self, base_id):
        return self.by_id.get(base_id)

    def conditions(self, row):
        """Conditions de la ligne, renvoi compris (ligne 11 -> ligne 1, ligne 21 -> ligne 20)."""
        own = list(row["conditions"])
        if row.get("refusal_ref"):
            ref = self.rows[row["refusal_ref"]]
            own = [c for c in ref["conditions"] if c["effet"] == "refus"] + own
        return own


_GRID = None


def load():
    global _GRID
    if _GRID is None:
        _GRID = Grid()
    return _GRID
