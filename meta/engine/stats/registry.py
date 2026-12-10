"""Registre des indicateurs et listes blanches (étape 1, palier B, tâches B6 et B7).

registre-v1.json est construit par script depuis l'export figé
tests/fixtures/cahier-rev84-listes.json (cahier rev 84 : lignes « Indicateurs » des modules 1 à
6, tableau « Listes blanches », phrase « Jamais sur une liste blanche »). Aucun identifiant n'y
est inventé.

Pour chaque identifiant :
  status_module  statut écrit par la ligne du module (« publiable », « exploratoire »), ou
                 None quand la ligne ne le précise pas ;
  grid_row       ligne de grille rattachée, ou None.
Statut effectif (effective_status) :
  - sans ligne de grille : « non_publiable » (cahier : « Sans ligne dans ce tableau, un
    indicateur n'est pas publié ») — c'est le cas de 20 identifiants, dont deck.core et
    evo.emergence, inscrits sur la liste blanche du Coach mais bloqués (décision du 10 décembre) ;
  - ligne ou module exploratoire : « exploratoire » ;
  - sinon « publiable ».
Les « comparaisons entre variantes » et les « séries à l'intérieur d'une période » n'ont pas
d'identifiant : ce sont des catégories, toujours exploratoires.
"""
import json
import os

from .grid import file_sha256
from .indicator import base_id

HERE = os.path.dirname(os.path.abspath(__file__))
REGISTRY_PATH = os.path.join(HERE, "registre-v1.json")


class RegistryError(ValueError):
    pass


class Registry:
    def __init__(self, path=REGISTRY_PATH):
        with open(path, encoding="utf-8") as f:
            self.data = json.load(f)
        self.sha256 = file_sha256(path)
        self.by_id = {}
        for i in self.data["indicators"]:
            if i["id"] in self.by_id:
                raise RegistryError(f"identifiant en double : {i['id']}")
            self.by_id[i["id"]] = i
        self.categories = {c["code"]: c for c in self.data["categories"]}
        self.whitelists = {k: [it["id"] for it in v["items"]] for k, v in self.data["whitelists"].items()}
        self.conditions = {k: {it["id"]: it["condition"] for it in v["items"]} for k, v in self.data["whitelists"].items()}
        self.never_ids = {n["id"] for n in self.data["never"] if "id" in n}
        self.never_categories = {n["categorie"] for n in self.data["never"] if "categorie" in n}
        self.never_levels = {n["niveau"] for n in self.data["never"] if "niveau" in n}

    def get(self, iid):
        return self.by_id.get(base_id(iid))

    def effective_status(self, iid, grid):
        """non_publiable | exploratoire | publiable ; None si l'identifiant est inconnu."""
        i = self.get(iid)
        if i is None:
            return None
        if i["grid_row"] is None:
            return "non_publiable"
        row = grid.rows[i["grid_row"]]
        if row["status"] == "exploratoire" or i["status_module"] == "exploratoire":
            return "exploratoire"
        return "publiable"

    def in_publishable_lists(self, iid):
        """Contrôle croisé (test transverse 4) : présent dans une ligne « Indicateurs » et pas
        seulement parmi les exploratoires (module 5 « Indicateurs exploratoires », module 4
        marqués exploratoires)."""
        i = self.get(iid)
        return i is not None and i["status_module"] != "exploratoire"

    def cross_check(self, grid):
        """Problèmes du contrôle croisé des listes blanches (liste vide : conforme)."""
        out = []
        for reader, ids in self.whitelists.items():
            for iid in ids:
                if not self.in_publishable_lists(iid):
                    out.append(f"{reader} : {iid} absent des listes publiables ou seulement exploratoire")
                if iid in self.never_ids:
                    out.append(f"{reader} : {iid} figure dans la liste « jamais »")
        for iid in self.by_id:
            row = self.by_id[iid]["grid_row"]
            if row is not None and grid.rows[row]["id"] != iid:
                out.append(f"{iid} : rattaché à la ligne {row}, qui porte {grid.rows[row]['id']}")
        return out


_REG = None


def load():
    global _REG
    if _REG is None:
        _REG = Registry()
    return _REG
