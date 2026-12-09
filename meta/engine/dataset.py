"""Jeux de données (étape 0) : real, test, reference, simulation.

Règle : un dossier de données = un jeu de données. Le jeu est déclaré dans un fichier marqueur
`_dataset.json` à la racine du dossier, et chaque tournoi, participation, match et journal
d'import porte aussi le champ `dataset`.

  real        données réelles ; seul jeu admis dans meta/db (le dossier du dépôt)
  test        données de test ; dossiers temporaires uniquement
  simulation  données simulées (étape 2) ; en mémoire ou dossiers temporaires uniquement
  reference   les 13 listes de référence ; jamais stockées ni importées (lues au calcul,
              étape 4) : un enregistrement « reference » dans un dossier est une erreur

Un dossier sans marqueur reste lisible (contrôle, population), mais refuse tout import.
"""
import json
import os

LABELS = ("real", "test", "reference", "simulation")
STORABLE = ("real", "test", "simulation")
MARKER = "_dataset.json"
TAGGED_TABLES = ("tournaments", "entries", "matches", "import_runs")

# meta/engine/dataset.py -> meta/db : le seul dossier qui peut (et doit) être « real ».
# DB_DIR est le chemin attendu, non résolu ; REAL_DB son chemin résolu (liens symboliques suivis).
# Si meta/db est lui-même un lien symbolique, aucun dossier n'est accepté comme « real » :
# un lien pourrait faire passer un autre dossier pour les données réelles.
DB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "db")
REAL_DB = os.path.realpath(DB_DIR)


class DatasetError(ValueError):
    pass


def real_db_problem(root):
    """None si `root` est bien le dossier meta/db autorisé, sinon le motif du refus.
    Les chemins sont comparés une fois résolus (liens symboliques, « .. »), et meta/db ne doit
    pas être un lien symbolique."""
    if os.path.islink(DB_DIR):
        return "meta/db est un lien symbolique : jeu « real » refusé"
    if os.path.realpath(root) != REAL_DB:
        return "jeu « real » déclaré hors de meta/db"
    return None


def is_real_db(root):
    """Vrai si `root` est le dossier meta/db autorisé (chemin résolu, meta/db non symbolique)."""
    return real_db_problem(root) is None


def inside_real_db(path):
    p = os.path.realpath(path)
    return p == REAL_DB or p.startswith(REAL_DB + os.sep)


def read_marker(root):
    """Retourne (jeu, problème). jeu = None si le marqueur est absent ou invalide."""
    p = os.path.join(root, MARKER)
    if not os.path.exists(p):
        return None, f"jeu de données non déclaré ({MARKER} absent)"
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        return None, f"{MARKER} illisible : {e}"
    ds = d.get("dataset") if isinstance(d, dict) else None
    if ds not in STORABLE:
        return None, f"{MARKER} : jeu de données invalide {ds!r} (attendu : {', '.join(STORABLE)})"
    return ds, None


def write_marker(root, dataset):
    """Déclare le jeu d'un dossier neuf. Refuse meta/db pour tout autre jeu que real,
    tout dossier hors meta/db pour real, et tout dossier déjà déclaré."""
    if dataset not in STORABLE:
        raise DatasetError(f"jeu de données non stockable : {dataset!r}")
    if dataset == "real" and not is_real_db(root):
        raise DatasetError(f"le jeu « real » n'est admis que dans meta/db ({real_db_problem(root)})")
    if dataset != "real" and inside_real_db(root):
        raise DatasetError(f"le jeu « {dataset} » ne peut pas être déclaré dans meta/db")
    p = os.path.join(root, MARKER)
    if os.path.exists(p):
        raise DatasetError(f"{MARKER} existe déjà dans {root}")
    os.makedirs(root, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(json.dumps({"dataset": dataset}, ensure_ascii=False) + "\n")


def require_importable(store, dataset):
    """Contrôle d'un import : jeu déclaré dans le fichier = jeu du dossier, jamais reference."""
    if dataset == "reference":
        raise DatasetError("le jeu « reference » n'est jamais importé (listes lues au calcul)")
    if dataset not in STORABLE:
        raise DatasetError(f"dataset invalide : {dataset!r} (attendu : {', '.join(STORABLE)})")
    if store.dataset is None:
        raise DatasetError(f"import refusé : {store.dataset_problem}")
    if dataset != store.dataset:
        raise DatasetError(f"import refusé : fichier « {dataset} », dossier « {store.dataset} »")
    if store.dataset != "real" and inside_real_db(store.root):
        raise DatasetError("import refusé : meta/db n'accepte que le jeu « real »")
    if store.dataset == "real" and not is_real_db(store.root):
        raise DatasetError(f"import refusé : {real_db_problem(store.root)}")


def require_dataset(store, dataset):
    """Contrôle d'une lecture analytique : le dossier doit déclarer exactement le jeu demandé."""
    if dataset not in LABELS:
        raise DatasetError(f"jeu de données inconnu : {dataset!r}")
    if store.dataset is None:
        raise DatasetError(f"lecture refusée : {store.dataset_problem}")
    if store.dataset != dataset:
        raise DatasetError(f"lecture refusée : jeu demandé « {dataset} », dossier « {store.dataset} »")
    if dataset == "real" and not is_real_db(store.root):
        raise DatasetError(f"lecture refusée : {real_db_problem(store.root)}")
    if dataset != "real" and inside_real_db(store.root):
        raise DatasetError(f"lecture refusée : meta/db ne peut être lu que comme « real »")


def check_store(store):
    """Erreurs d'intégrité liées au jeu de données."""
    errs = []
    if store.dataset is None:
        errs.append(store.dataset_problem)
    elif inside_real_db(store.root) and store.dataset != "real":
        errs.append(f"meta/db doit être déclaré « real » (déclaré « {store.dataset} »)")
    elif store.dataset == "real" and not is_real_db(store.root):
        errs.append(real_db_problem(store.root))
    for name in TAGGED_TABLES:
        for r in store.all(name):
            ds = r.get("dataset")
            if ds is None:
                errs.append(f"{r['id']} : sans jeu de données (antérieur au format 2 : à réimporter)")
            elif ds == "reference":
                errs.append(f"{r['id']} : jeu « reference » stocké (interdit)")
            elif ds != store.dataset:
                errs.append(f"{r['id']} : jeu « {ds} » dans un dossier « {store.dataset} »")
    return errs
