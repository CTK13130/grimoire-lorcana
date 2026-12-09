"""Stockage des données brutes : un fichier JSONL par table dans meta/db/.

- Une ligne = un enregistrement, trié par id : les diffs Git restent lisibles et l'historique
  complet est conservé par Git.
- Le Store ne contient que des données brutes ; aucune statistique n'y est écrite.

Transactions en mémoire
-----------------------
`with store.transaction():` prend un instantané complet des tables. Si une exception sort du
bloc, toutes les tables sont restaurées à l'identique (aucune modification partielle ne reste
en mémoire). run_import() et decide() s'exécutent dans une transaction.

Portée de l'atomicité de save()
-------------------------------
Chaque fichier est remplacé de façon atomique (fichier temporaire + os.replace), mais un
remplacement de plusieurs fichiers n'est pas atomique au niveau du système de fichiers.
Pour qu'une interruption (coupure, plantage) ne laisse pas un mélange d'ancien et de nouveau,
save() procède en trois temps :
  1. écriture de tous les fichiers temporaires ;
  2. écriture atomique d'un journal `_commit.json` qui liste les remplacements à faire ;
  3. remplacements, puis suppression du journal.
Si le processus s'arrête après l'étape 2, le prochain Store() trouve le journal et termine les
remplacements (reprise en avant). S'il s'arrête avant, le journal n'existe pas : les fichiers
définitifs sont intacts et les temporaires orphelins sont supprimés.
Limite : cette garantie suppose que le disque respecte os.replace ; elle ne protège pas contre
deux processus qui écrivent en même temps dans meta/db/ (un seul écrivain à la fois).
"""
import contextlib
import copy
import json
import os
import tempfile

from .dataset import read_marker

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
    "identity_links",   # équivalences de pseudonymes validées à la main
    "disputes",         # données contestées (conflits entre sources), ouvertes / tranchées / annulées
    "periods",          # périodes de méta (table modifiée à la main, sources officielles), étape 0
)
JOURNAL = "_commit.json"


def dumps(rec):
    return json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Store:
    def __init__(self, root):
        self.root = root
        self._recover()
        # jeu de données déclaré par le marqueur _dataset.json (étape 0) ; None si absent ou invalide
        self.dataset, self.dataset_problem = read_marker(root)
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

    # ---- fichiers ------------------------------------------------------------------
    def path(self, name):
        return os.path.join(self.root, name + ".jsonl")

    def _recover(self):
        if not os.path.isdir(self.root):
            return
        j = os.path.join(self.root, JOURNAL)
        if os.path.exists(j):
            with open(j, encoding="utf-8") as f:
                plan = json.load(f)
            for tmp, final in plan["replace"]:
                tmp, final = os.path.join(self.root, tmp), os.path.join(self.root, final)
                if os.path.exists(tmp):
                    os.replace(tmp, final)
            os.remove(j)
        for f in os.listdir(self.root):
            if f.startswith(".") and f.endswith(".tmp"):
                os.remove(os.path.join(self.root, f))

    def save(self):
        os.makedirs(self.root, exist_ok=True)
        staged = []
        try:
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
                    f.flush()
                    os.fsync(f.fileno())
                staged.append((os.path.basename(tmp), os.path.basename(p)))
        except BaseException:
            for tmp, _ in staged:
                with contextlib.suppress(OSError):
                    os.remove(os.path.join(self.root, tmp))
            raise
        if not staged:
            return
        j = os.path.join(self.root, JOURNAL)
        fd, jt = tempfile.mkstemp(dir=self.root, prefix=".journal", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"replace": staged}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(jt, j)                      # point de validation
        for tmp, final in staged:
            os.replace(os.path.join(self.root, tmp), os.path.join(self.root, final))
        os.remove(j)

    # ---- accès ---------------------------------------------------------------------
    def get(self, name, id_):
        return self.t[name].get(id_)

    def all(self, name):
        return [self.t[name][k] for k in sorted(self.t[name])]

    def put(self, name, rec):
        self.t[name][rec["id"]] = rec
        return rec

    # ---- transactions en mémoire ---------------------------------------------------------
    def snapshot(self):
        return copy.deepcopy(self.t)

    def restore(self, snap):
        self.t = snap

    @contextlib.contextmanager
    def transaction(self):
        snap = self.snapshot()
        try:
            yield self
        except BaseException:
            self.restore(snap)
            raise
