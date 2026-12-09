"""Stockage des données brutes : un fichier JSONL par table dans meta/db/.

- Une ligne = un enregistrement, trié par id : les diffs Git restent lisibles et l'historique
  complet est conservé par Git.
- Écriture atomique (fichier temporaire puis renommage).
- Le Store ne contient que des données brutes ; aucune statistique n'y est écrite.
"""
import json
import os
import tempfile

TABLES = (
    "sources",          # registre des sources et de leurs conditions d'utilisation
    "tournaments",      # tournois (fusionnés entre sources)
    "entries",          # participations : joueur pseudonymisé, place, bilan, decklist
    "decklists",        # listes (adressées par leur contenu)
    "matches",          # confrontations
    "unresolved",       # lignes de cartes non reconnues
    "reviews",          # rapprochements de tournois en attente / décidés
    "merges",           # journal des fusions de tournois
    "import_runs",      # journal des imports
)


def dumps(rec):
    return json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Store:
    def __init__(self, root):
        self.root = root
        self.t = {name: {} for name in TABLES}
        for name in TABLES:
            p = self.path(name)
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    for n, line in enumerate(f, 1):
                        line = line.strip()
                        if not line:
                            continue
                        rec = json.loads(line)
                        if "id" not in rec:
                            raise ValueError(f"{p}:{n} : enregistrement sans id")
                        if rec["id"] in self.t[name]:
                            raise ValueError(f"{p}:{n} : id en double {rec['id']}")
                        self.t[name][rec["id"]] = rec

    def path(self, name):
        return os.path.join(self.root, name + ".jsonl")

    def get(self, name, id_):
        return self.t[name].get(id_)

    def all(self, name):
        return [self.t[name][k] for k in sorted(self.t[name])]

    def put(self, name, rec):
        self.t[name][rec["id"]] = rec
        return rec

    def save(self):
        os.makedirs(self.root, exist_ok=True)
        for name in TABLES:
            p = self.path(name)
            body = "".join(dumps(self.t[name][k]) + "\n" for k in sorted(self.t[name]))
            old = None
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    old = f.read()
            if old == body:
                continue
            fd, tmp = tempfile.mkstemp(dir=self.root, prefix="." + name, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(body)
            os.replace(tmp, p)
