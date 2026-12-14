"""Empreintes des entrées d'un calcul (étape 1, palier C, tâche C1 ; décisions D2 et D3).

Cahier rev 84 : « inputs : empreintes de meta/db, de la base de cartes et version du moteur » ;
« Le fichier meta-stats.json se reconstruit à l'identique à partir de meta/db, de la base de
cartes et de la version du moteur » ; tests transverses 6 : même sortie « quel que soit l'ordre
des lignes ».

Toutes les empreintes sont des SHA-256 calculés sur une représentation canonique et
déterministe. SHA-256 est résistant aux collisions : deux contenus différents ne donnent pas la
même empreinte en pratique (aucune collision connue), sans que ce soit une impossibilité absolue.

Empreinte du dossier de données (D2) — normalisation, version « meta-db-v1 » :
  - les tables connues du stockage (store.TABLES), dans cet ordre fixe ; une table absente vaut
    une table vide ;
  - chaque ligne non vide est lue comme JSON puis réécrite en JSON canonique : clés triées,
    séparateurs « , » et « : », UTF-8, textes non modifiés (aucune normalisation Unicode),
    nombres tels que lus, aucun champ ignoré ;
  - les lignes d'une table sont triées ; l'empreinte couvre, pour chaque table, son nom, son
    nombre de lignes et ses lignes ;
  - le marqueur _dataset.json est compris (JSON canonique) ;
  - README.md est exclu, nommément ; tout autre fichier ou dossier (journal d'écriture en cours,
    fichier temporaire, fichier inconnu) fait refuser le calcul : FingerprintError.
L'ordre des lignes et la mise en forme n'entrent pas dans l'empreinte ; le contenu, entièrement.

Base de cartes (D3) : identity_sha256 de l'index (identifiants, regroupements d'écriture et
encres, en JSON compact trié), indépendante de la mise en forme du fichier ; l'empreinte brute du
fichier est gardée à part (en-tête expert).

Champ inputs de chaque indicateur (décision 5 du plan d'étape 1, confirmée le 14 décembre) :
empreintes de la base, des cartes, de la politique de population et de la table des périodes,
en plus du moteur, de la grille et du registre déjà portés depuis le palier B. Les mêmes figurent
dans l'en-tête du fichier publiable ; le fichier expert garde toutes les empreintes.
"""
import hashlib
import json
import os

from ..store import JOURNAL, TABLES
from ..dataset import MARKER
from .. import version
from . import build as B
from . import grid as G
from . import registry as R

DB_SCHEME = "meta-db-v1"
EXCLUDED_FILES = ("README.md",)


class FingerprintError(ValueError):
    pass


def canon(obj):
    """JSON canonique : clés triées, séparateurs fixes, UTF-8 sans échappement."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha_obj(obj):
    return sha_text(canon(obj))


def file_sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def db_fingerprint(root):
    """Empreinte canonique du dossier de données, indépendante de l'ordre des lignes (D2)."""
    if not os.path.isdir(root):
        raise FingerprintError(f"dossier de données introuvable : {root}")
    known = {t + ".jsonl" for t in TABLES} | {MARKER}
    unexpected = []
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if name in EXCLUDED_FILES and os.path.isfile(p):
            continue
        if name not in known or not os.path.isfile(p):
            unexpected.append(name)
    if unexpected:
        hint = " (écriture interrompue ?)" if JOURNAL in unexpected or any(u.endswith(".tmp") for u in unexpected) else ""
        raise FingerprintError("fichiers inattendus dans le dossier de données" + hint + " : " + ", ".join(unexpected))
    h = hashlib.sha256()
    h.update(f"{DB_SCHEME}\n".encode())
    mp = os.path.join(root, MARKER)
    if os.path.exists(mp):
        with open(mp, encoding="utf-8") as f:
            try:
                marker = canon(json.load(f))
            except ValueError as e:
                raise FingerprintError(f"{MARKER} illisible : {e}")
    else:
        marker = ""
    h.update(f"{MARKER}\n{marker}\n".encode())
    for t in TABLES:
        p = os.path.join(root, t + ".jsonl")
        lines = []
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    if not line.strip():
                        continue
                    try:
                        lines.append(canon(json.loads(line)))
                    except ValueError as e:
                        raise FingerprintError(f"{t}.jsonl:{n} : JSON illisible ({e})")
        lines.sort()
        h.update(f"{t}\n{len(lines)}\n".encode())
        for line in lines:
            h.update(line.encode("utf-8") + b"\n")
    return h.hexdigest()


def periods_fingerprint(store):
    return sha_obj(sorted((p for p in store.all("periods")), key=canon))


def inputs(store, index, prep):
    """Empreintes d'une exécution : {"indicateur": champs ajoutés à chaque indicateur (D3),
    "complet": toutes les empreintes (en-tête expert)}."""
    v = version.info()
    grid, reg = G.load(), R.load()
    db = db_fingerprint(store.root)
    cards = index.identity_sha256
    policy, periods = sha_obj(prep["policy"]), periods_fingerprint(store)
    per_indicator = {"meta_db_sha256": db, "cartes_sha256": cards,
                     "politique_population_sha256": policy, "table_periodes_sha256": periods}
    full = {
        "meta_db_sha256": db, "meta_db_schema": DB_SCHEME, "cartes_sha256": cards,
        "cartes_fichier_sha256": index.file_sha256, "cartes_en_fichier_sha256": index.en_file_sha256,
        "moteur_version": v["version"], "moteur_canal": v["channel"], "moteur_code_sha256": v["code_sha256"],
        "grille_sha256": grid.sha256, "registre_sha256": reg.sha256,
        "cahier_grille_sha256": file_sha256(B.GRID_EXPORT), "cahier_listes_sha256": file_sha256(B.LISTS_EXPORT),
        "politique_population_sha256": policy, "table_periodes_sha256": periods,
    }
    return {"indicateur": per_indicator, "complet": full}
