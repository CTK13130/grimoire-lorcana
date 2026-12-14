"""Lecture contrôlée des fichiers de sortie (étape 1, palier C, tâche C6 ; barrière B5 ; D8).

Écrit sans importer output.py ni reliability.py : une erreur dans l'écrivain ne se retrouve pas
dans ce contrôle. Deux usages :
  verify_publication(dossier, jeu)  relecture de la paire écrite (juste après l'écriture, rapport,
                                    vue experte) : liste des problèmes, vide si la publication est
                                    complète et valide ;
  lire(lecteur, chemin)             contrat de lecture du futur onglet Deck → Coach et de Meta
                                    Evolution : meta-stats.json seul, jamais le fichier expert.

Une publication est valide seulement si : aucun journal d'écriture n'est présent (une écriture
interrompue entre les deux renommages n'est jamais tenue pour valide) ; les deux fichiers sont là,
sous leur forme exacte ; même jeu, même exécution, même état de la base et du moteur ; le fichier
expert porte l'empreinte exacte du fichier publiable ; chaque indicateur est dans le bon fichier,
du bon jeu, rattaché aux mêmes empreintes ; aucune clé de personne.

Limites, conservées explicitement :
  - B5 contrôle la cohérence d'un fichier, pas son authenticité : un fichier modifié à la main de
    façon cohérente lui échappe. La parade relève de l'intégration (l'appli ne reçoit le fichier
    que par la publication du moteur, qui le recalcule et compare les empreintes) ;
  - lire() ne lit pas le fichier expert : il s'appuie sur l'absence de journal d'écriture pour
    savoir que la paire est complète.

Règles de lecture (D8) : celles du fichier doivent être exactement celles du registre du moteur ;
elles ne font que filtrer. Une liste blanche ne lève jamais un blocage : seul un indicateur
publiable de niveau faible à bonne, publiable au registre, sur une ligne de grille validée et sans
méthode manquante, est lisible. matchup.ev_observed (ligne 20) reste refusé.
"""
import hashlib
import json
import os
import re

from . import grid as G
from . import registry as R
from . import whitelist as W

FORMAT = 1
# empreintes portées par l'en-tête publiable et par chaque indicateur (décision 5, 14 décembre)
INPUT_KEYS = ("meta_db_sha256", "cartes_sha256", "politique_population_sha256", "table_periodes_sha256",
              "grille_sha256", "registre_sha256")
ADMITTED_LEVELS = ("faible", "moyenne", "bonne")
KINDS = {"public": "meta-stats", "expert": "meta-stats-expert"}
PERSON = re.compile(r"(?<![0-9a-z])p_[0-9a-f]{16}(?![0-9a-f])|sans_pseudonyme:")
HEADER_PUBLIC = {"fichier", "format", "jeu", "moteur", "empreintes", "execution_sha256", "regles_de_lecture",
                 "indicateurs"}
HEADER_EXPERT = {"fichier", "format", "jeu", "moteur", "empreintes", "execution_sha256", "fichier_publiable_sha256",
                 "politique_population", "population", "perimetres", "exclusions", "enregistrements_exclus",
                 "formats_refuses", "indicateurs"}


class ReadRefused(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("lecture refusée :\n- " + "\n- ".join(self.problems))


def names(dataset):
    sfx = "" if dataset == "real" else "." + dataset
    return {"public": f"meta-stats{sfx}.json", "expert": f"meta-stats-expert{sfx}.json",
            "journal": f".meta-stats{sfx}.ecriture.json"}


def _form(doc):
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=1) + "\n"


def _scope_key(sc):
    return "|".join("-" if sc.get(k) is None else str(sc.get(k))
                    for k in ("dataset", "format", "period_id", "phase", "best_of", "definitions_version"))


def expected_rules(reg=None):
    reg = reg or R.load()
    return {"registre_sha256": reg.sha256, "statut_admis": "publiable", "niveaux_admis": list(ADMITTED_LEVELS),
            "lecteurs": {r: {"liste_blanche": sorted(reg.whitelists[r]), "complements": dict(sorted(W.COMPLEMENTS[r].items()))}
                         for r in W.READERS}}


def _blocked(iid, grid, reg):
    st = reg.effective_status(iid, grid)
    if st != "publiable":
        return f"statut du registre « {st} »"
    row = grid.rows[reg.get(iid)["grid_row"]]
    if row.get("interpretation_en_attente"):
        return f"ligne {row['n']} : regle_non_validee"
    if row.get("method_required"):
        return f"ligne {row['n']} : méthode exigée non disponible"
    return None


def check_document(doc, kind, dataset):
    """Problèmes d'un document de sortie (« public » ou « expert ») du jeu attendu."""
    p = []
    if not isinstance(doc, dict):
        return ["document : objet attendu"]
    head = HEADER_PUBLIC if kind == "public" else HEADER_EXPERT
    if set(doc) != head:
        p.append(f"en-tête : champs {sorted(set(doc) ^ head)}")
        return p
    if doc["fichier"] != KINDS[kind]:
        p.append(f"fichier « {doc['fichier']} » au lieu de « {KINDS[kind]} »")
    if doc["format"] != FORMAT:
        p.append(f"format {doc['format']!r} inconnu")
    if doc["jeu"] != dataset:
        p.append(f"jeu « {doc['jeu']} » au lieu de « {dataset} »")
    emp = doc["empreintes"] if isinstance(doc["empreintes"], dict) else {}
    for k in INPUT_KEYS:
        if not re.fullmatch(r"[0-9a-f]{64}", str(emp.get(k))):
            p.append(f"empreintes : {k} manquante")
    if kind == "public" and doc["regles_de_lecture"] != expected_rules():
        p.append("règles de lecture différentes du registre du moteur")
    grid, reg = G.load(), R.load()
    inds = doc["indicateurs"] if isinstance(doc["indicateurs"], list) else []
    keys = []
    for ind in inds:
        iid = ind.get("id") if isinstance(ind, dict) else None
        if not isinstance(ind, dict) or not isinstance(ind.get("scope"), dict):
            p.append(f"{iid} : indicateur sans périmètre")
            continue
        keys.append((iid, _scope_key(ind["scope"])))
        if ind["scope"].get("dataset") != dataset:
            p.append(f"{iid} : jeu « {ind['scope'].get('dataset')} » dans un fichier « {dataset} »")
        inp = ind.get("inputs") or {}
        for k in INPUT_KEYS:
            if inp.get(k) != emp.get(k):
                p.append(f"{iid} : {k} différent de l'en-tête")
        if (inp.get("moteur") or {}).get("code_sha256") != (doc["moteur"] or {}).get("code_sha256"):
            p.append(f"{iid} : moteur différent de l'en-tête")
        level = (ind.get("reliability") or {}).get("level")
        public_like = ind.get("status") == "publiable" and level in ADMITTED_LEVELS
        if kind == "public":
            if not public_like:
                p.append(f"{iid} : statut « {ind.get('status')} », niveau « {level} » dans le fichier publiable")
            else:
                why = _blocked(iid or "", grid, reg)
                if why:
                    p.append(f"{iid} : bloqué ({why}) dans le fichier publiable")
        elif public_like:
            p.append(f"{iid} : publiable de niveau {level} dans le fichier expert")
    if keys != sorted(keys) or len(set(keys)) != len(keys):
        p.append("indicateurs : ordre ou unicité")
    if PERSON.search(json.dumps(doc, ensure_ascii=False)):
        p.append("clé de personne présente")
    return p


def _load(path):
    with open(path, "rb") as f:
        raw = f.read()
    try:
        doc = json.loads(raw.decode("utf-8"))
    except ValueError as e:
        return None, raw, f"{os.path.basename(path)} illisible : {e}"
    return doc, raw, None


def verify_publication(out_dir, dataset, *, journal_allowed=False):
    """Problèmes de la paire publiée dans out_dir pour ce jeu ; liste vide : publication valide.
    journal_allowed : seulement pour l'écrivain, entre les renommages et la validation."""
    n = names(dataset)
    p = []
    if not journal_allowed and os.path.exists(os.path.join(out_dir, n["journal"])):
        return ["publication incomplète : journal d'écriture présent (écriture interrompue ou en cours)"]
    docs, raws = {}, {}
    for kind in ("public", "expert"):
        path = os.path.join(out_dir, n[kind])
        if not os.path.exists(path):
            p.append(f"{n[kind]} absent : publication incomplète")
            continue
        doc, raw, err = _load(path)
        if err:
            p.append(err)
            continue
        if _form(doc).encode("utf-8") != raw:
            p.append(f"{n[kind]} : forme non canonique (fichier modifié hors du moteur ?)")
        p += [f"{n[kind]} : {x}" for x in check_document(doc, kind, dataset)]
        docs[kind], raws[kind] = doc, raw
    if p:
        return p
    pub, exp = docs["public"], docs["expert"]
    if pub["execution_sha256"] != exp["execution_sha256"]:
        p.append("les deux fichiers viennent d'exécutions différentes")
    if exp["fichier_publiable_sha256"] != hashlib.sha256(raws["public"]).hexdigest():
        p.append("le fichier expert ne correspond pas à ce fichier publiable")
    for k in INPUT_KEYS:
        if pub["empreintes"][k] != exp["empreintes"].get(k):
            p.append(f"empreinte {k} différente entre les deux fichiers")
    if pub["moteur"] != exp["moteur"]:
        p.append("moteur différent entre les deux fichiers")
    return p


def lire(lecteur, path, *, dataset="real"):
    """Contrat de lecture du Coach et de Meta Evolution : {"entete", "autorises", "complements",
    "refus"}. Lève ReadRefused si le fichier n'est pas un meta-stats.json valide du jeu attendu."""
    if lecteur not in W.READERS:
        raise ReadRefused([f"lecteur inconnu : {lecteur!r}"])
    n = names(dataset)
    if os.path.basename(path) != n["public"]:
        raise ReadRefused([f"seul {n['public']} est lu (jamais le fichier expert ni un autre fichier)"])
    if os.path.exists(os.path.join(os.path.dirname(path) or ".", n["journal"])):
        raise ReadRefused(["publication incomplète : journal d'écriture présent"])
    doc, raw, err = _load(path)
    if err:
        raise ReadRefused([err])
    probs = check_document(doc, "public", dataset)
    if not probs and _form(doc).encode("utf-8") != raw:
        probs.append("forme non canonique (fichier modifié hors du moteur ?)")
    if probs:
        raise ReadRefused(probs)
    sel = W.select(lecteur, doc["indicateurs"])
    return {"entete": {k: doc[k] for k in ("fichier", "format", "jeu", "moteur", "empreintes", "execution_sha256")},
            "autorises": sel["autorises"], "complements": sel["complements"], "refus": sel["refus"]}
