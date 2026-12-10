"""Conversion explicite d'un fichier « lme-import/1 » en « lme-import/2 » (étape 0).

Rien n'est deviné : les informations que le format 1 ne contient pas (jeu de données, nombre de
manches, distinction des nuls) sont fournies par l'utilisateur, et toute contradiction avec le
fichier d'origine est refusée.

  - `dataset` : real, test ou simulation (jamais reference) ;
  - `best_of` (et `best_of_top`) : refus si le fichier en donne déjà une valeur différente ;
  - `draws` : « distinguished » ou « undistinguished ». Le format 1 ne sait pas exprimer un nul
    volontaire : un fichier qui contient des nuls n'est convertible qu'en « undistinguished »
    (ses nuls deviennent « non précisés »), sauf correction manuelle du fichier par l'utilisateur ;
  - un champ `dataset` ou `draws_distinguished` déjà présent dans le fichier doit être identique
    à l'option donnée, sinon la conversion est refusée (jamais remplacé en silence) ;
  - seuls les motifs du format 1 (played, abandon, forfeit) sont admis : un autre motif est refusé.

Le fichier d'origine n'est jamais modifié ; la sortie ne peut pas être écrite dans meta/db ni
remplacer un fichier existant.
"""
import copy
import json
import os

from .dataset import STORABLE, inside_real_db

V1, V2 = "lme-import/1", "lme-import/2"
DRAWS = ("distinguished", "undistinguished")
V1_REASONS = ("played", "abandon", "forfeit")   # seuls motifs du format 1


class UpgradeError(ValueError):
    pass


def upgrade(doc, *, dataset, best_of, best_of_top=None, draws):
    if not isinstance(doc, dict) or doc.get("schema") != V1:
        raise UpgradeError(f"le fichier n'est pas au format {V1}")
    if dataset not in STORABLE:
        raise UpgradeError(f"dataset invalide : {dataset!r} (real, test ou simulation ; reference n'est jamais importé)")
    if best_of not in (1, 3) or (best_of_top is not None and best_of_top not in (1, 3)):
        raise UpgradeError("best_of et best_of_top valent 1 ou 3")
    if draws not in DRAWS:
        raise UpgradeError(f"draws vaut {' ou '.join(DRAWS)}")
    want = {"dataset": dataset, "draws_distinguished": draws == "distinguished"}
    for k, v in want.items():
        if k in doc and doc[k] != v:
            raise UpgradeError(f"le fichier contient déjà {k} = {doc[k]!r}, {v!r} demandé : contradiction, "
                               "rien n'est converti")
    for m in doc.get("matches") or []:
        r = m.get("reason") if isinstance(m, dict) else None
        if r is not None and str(r).lower() not in V1_REASONS:
            raise UpgradeError(f"motif {r!r} inconnu du format 1 (admis : {', '.join(V1_REASONS)}) : "
                               "rien n'est converti")
    out = copy.deepcopy(doc)
    t = out.get("tournament")
    if not isinstance(t, dict):
        raise UpgradeError("tournament manquant")
    st = t.get("structure")
    if st is None:
        st = {}
    if not isinstance(st, dict):
        raise UpgradeError("tournament.structure invalide")
    for k, v in (("best_of", best_of), ("best_of_top", best_of_top)):
        if v is None:
            continue
        if k in st and st[k] != v:
            raise UpgradeError(f"tournament.structure.{k} vaut {st[k]!r} dans le fichier, {v!r} demandé : "
                               "contradiction, rien n'est converti")
        st[k] = v
    t["structure"] = st
    matches = out.get("matches") or []
    has_draw = any(isinstance(m, dict) and str(m.get("result", "")).lower() == "draw" for m in matches)
    if draws == "distinguished" and has_draw:
        raise UpgradeError("le fichier contient des nuls sans préciser s'ils sont joués ou volontaires : "
                           "conversion possible seulement avec --draws undistinguished, ou après correction "
                           "manuelle du fichier")
    if draws == "undistinguished":
        for m in matches:
            if isinstance(m, dict) and str(m.get("result", "")).lower() == "draw":
                if m.get("reason") not in (None, "played"):
                    raise UpgradeError(f"nul avec un motif inattendu : {m.get('reason')!r}")
                m.pop("reason", None)
    out["schema"] = V2
    out["dataset"] = dataset
    out["draws_distinguished"] = draws == "distinguished"
    return out


def upgrade_file(src, dst, **kw):
    if inside_real_db(dst):
        raise UpgradeError("la sortie ne peut pas être écrite dans meta/db")
    if os.path.realpath(src) == os.path.realpath(dst):
        raise UpgradeError("la sortie doit être un nouveau fichier (l'original n'est jamais modifié)")
    if os.path.exists(dst):
        raise UpgradeError(f"{dst} existe déjà : rien n'est remplacé")
    with open(src, encoding="utf-8") as f:
        doc = json.load(f)
    new = upgrade(doc, **kw)
    with open(dst, "x", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return new
