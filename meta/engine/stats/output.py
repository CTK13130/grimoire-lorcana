"""Écriture des deux fichiers de sortie (étape 1, palier C, tâche C2 ; décisions D1 à D9).

Cahier rev 84, « Deux fichiers de sortie » : meta-stats.json pour les indicateurs au statut
publiable de niveau faible à bonne, seul fichier lu par l'appli, le Coach et Meta Evolution ;
meta-stats-expert.json pour les exploratoires et les anecdotiques, lu seulement par la vue
experte ; « la séparation est physique, pas seulement une étiquette ». Principes : seul real
alimente l'appli et le Coach ; le fichier se reconstruit à l'identique.

write(db_root, index, out_dir, dataset, indicators) écrit les deux fichiers ensemble, ou rien. Le
chemin du dossier de données est résolu une seule fois, au début (liens symboliques suivis) ; ce
chemin résolu sert ensuite à l'empreinte, à la lecture, à B1 et à B2 : un lien modifié pendant
l'exécution ne change pas le dossier lu ni le dossier contrôlé. Le dossier est relu depuis le
disque : l'empreinte est calculée avant toute ouverture (un journal d'écriture ou un fichier
temporaire dans le dossier fait refuser), puis vérifiée de nouveau après le calcul ; le dossier
n'est jamais modifié.

Barrières contre les données non réelles (validées le 10 décembre), chacune dans un code distinct :
  B1  dossier : dataset.py, integrity.py, scope.prepare() (existants), appelés par write() ;
  B2  nom : _b2_noms(), noms déduits du jeu de l'exécution, aucun paramètre de nom ; noms sans
      suffixe seulement si le dossier lu est le vrai meta/db (dataset.is_real_db). Limite connue :
      B1 et B2 dépendent du même chemin de référence de meta/db ;
  B3  rattachement : _b3_rattachement(), chaque indicateur appartient, à l'identique, à un
      périmètre de cette exécution, avec la même grille, le même registre et le même moteur ;
  B4  jeu de l'indicateur : _b4_jeu(), reliability.public_problems() (palier B) ;
  B5  relecture : _b5_relecture() appelle reader.verify_publication(), écrit sans importer ce
      module ni reliability.py ; en cas d'échec, les deux fichiers sont retirés.
Autres cloisons : destination recalculée (statut et niveau relus, jamais la destination annoncée),
revalidation par indicator.validate(), blocages du registre, de la grille et des méthodes
rejoués pour le fichier publiable (D8 : une liste blanche ne lève aucun blocage ; la ligne 20
reste refusée « regle_non_validee »).

Contenu (D1, D7, D8) :
  meta-stats.json : en-tête de lecture (fichier, format, jeu, moteur, empreintes, exécution,
  règles de lecture) et « indicateurs » (vide à l'étape 1 : aucun indicateur de module n'est
  calculé) ;
  meta-stats-expert.json : en-tête complet, politique de population, effectifs de la population,
  périmètres et effectifs, exclusions par motif, nombre d'enregistrements écartés, formats
  refusés, indicateurs non publiables (une seule liste ; les refus portent status « refus »), et
  l'empreinte du fichier publiable de la même exécution. Aucun indicateur dans les deux fichiers.
  Un enregistrement écarté peut porter plusieurs motifs (par exemple « absorbé par une fusion » et
  « tournoi non actif ») : il compte une fois dans « enregistrements_exclus » et une fois par motif
  dans « exclusions » ; les effectifs comptés ne le comptent jamais.

Écriture par paire (D6, précision du 10 décembre) :
  1. dossier de sortie : chemin résolu, jamais dans le dépôt (donc jamais dans meta/db ni www/) ;
     fichiers existants refusés sans replace=True ;
  2. deux fichiers temporaires écrits et synchronisés ;
  3. journal d'écriture écrit de façon atomique : à partir de ce point, la publication est
     « en cours » et aucun lecteur ne la tient pour valide ;
  4. renommage du fichier expert, puis du fichier publiable ;
  5. relecture B5 de la paire ;
  6. suppression du journal : point de validation.
Une interruption brutale entre les deux renommages laisse le journal : reader.verify_publication()
et reader.lire() refusent la publication ; recover() termine les renommages si les temporaires
sont complets et que la paire se vérifie, sinon retire les fichiers de cette publication. Une
interruption avant le journal laisse les anciens fichiers intacts et des temporaires orphelins,
retirés par recover().
"""
import copy
import hashlib
import json
import os
import tempfile

from .. import dataset as D
from .. import version
from . import fingerprints as F
from . import grid as G
from . import reader as RD
from . import registry as R
from .indicator import base_id, validate
from .reliability import AVAILABLE_METHODS, public_problems
from ..population import population
from ..store import Store
from .scope import PrepareRefused, participation_scope_id, prepare, scope_id
from .whitelist import COMPLEMENTS, READERS

FORMAT = 1
PUBLIC_LEVELS = ("faible", "moyenne", "bonne")
FILE_DATASETS = ("real", "test", "simulation")
# racine du dépôt : meta/engine/stats -> meta/engine -> meta -> dépôt
REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))


class OutputRefused(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("écriture refusée :\n- " + "\n- ".join(self.problems))


def serialize(doc):
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=1) + "\n"


def file_names(dataset):
    """Noms des fichiers d'un jeu : sans suffixe pour real seulement (D4 : reference refusé)."""
    if dataset not in FILE_DATASETS:
        raise OutputRefused([f"jeu « {dataset} » : aucun fichier de sortie à l'étape 1"
                             + (" (lu au calcul à partir de l'étape 4)" if dataset == "reference" else "")])
    sfx = "" if dataset == "real" else "." + dataset
    return {"public": f"meta-stats{sfx}.json", "expert": f"meta-stats-expert{sfx}.json",
            "journal": f".meta-stats{sfx}.ecriture.json"}


# ------------------------------------------------------------------ barrières ----
def _b2_noms(store, dataset):
    """B2 : noms déduits du jeu de l'exécution ; sans suffixe seulement pour le vrai meta/db."""
    if dataset == "real" and not D.is_real_db(store.root):
        raise OutputRefused([f"B2 : fichiers « real » refusés : {D.real_db_problem(store.root)}"])
    return file_names(dataset)


def _b3_rattachement(ind, prep, run):
    """B3 : l'indicateur appartient à un périmètre de cette exécution, à l'identique."""
    out = []
    sc = ind.get("scope")
    if not isinstance(sc, dict):
        return [f"B3 : {ind.get('id')} sans périmètre unique : rattachement impossible"]
    try:
        sid = scope_id(sc)
    except (KeyError, TypeError):
        return [f"B3 : {ind.get('id')} : périmètre mal formé"]
    known = prep["scopes"].get(sid)
    if known is None or known["scope"] != sc:
        out.append(f"B3 : {ind.get('id')} : périmètre {sid} absent de cette exécution")
    else:                                   # effectifs du socle recopiés dans l'indicateur : ceux de cette exécution
        empty = {"entries": {}, "matches": {}, "lists": {}}
        if ind.get("excluded") != prep["excluded"].get(sc["format"], empty):
            out.append(f"B3 : {ind.get('id')} : exclusions différentes de cette exécution")
        part = prep["scopes"].get(participation_scope_id(sc))
        n = (ind.get("sample") or {}).get("participations_perimetre")
        if n is not None and (part is None or n != part["entries"]):
            out.append(f"B3 : {ind.get('id')} : effectif du périmètre différent de cette exécution")
    if sc.get("dataset") != prep["dataset"]:
        out.append(f"B3 : {ind.get('id')} : jeu « {sc.get('dataset')} » dans une exécution « {prep['dataset']} »")
    inp = ind.get("inputs") or {}
    for k in ("grille_sha256", "registre_sha256"):
        if inp.get(k) != run["complet"][k]:
            out.append(f"B3 : {ind.get('id')} : {k} différent de cette exécution")
    m = inp.get("moteur") or {}
    if (m.get("version"), m.get("code_sha256")) != (run["complet"]["moteur_version"], run["complet"]["moteur_code_sha256"]):
        out.append(f"B3 : {ind.get('id')} : moteur différent de cette exécution")
    for k, v in run["indicateur"].items():
        if k in inp and inp[k] != v:
            out.append(f"B3 : {ind.get('id')} : {k} d'une autre exécution")
    return out


def _b4_jeu(ind, dataset):
    """B4 : jeu de l'indicateur = jeu du fichier publiable (palier B)."""
    return [f"B4 : {ind.get('id')} : {p}" for p in public_problems(ind, dataset)]


def _b5_relecture(out_dir, dataset, journal_allowed):
    """B5 : relecture indépendante de la paire écrite (reader.py)."""
    return RD.verify_publication(out_dir, dataset, journal_allowed=journal_allowed)


def _blocages(ind, grid, reg):
    """Blocages du registre, de la grille et des méthodes, rejoués pour le fichier publiable."""
    iid = ind.get("id", "")
    st = reg.effective_status(iid, grid)
    if st != "publiable":
        return [f"{iid} : statut du registre « {st} » : jamais publiable"]
    row = grid.rows[reg.get(iid)["grid_row"]]
    if row.get("interpretation_en_attente"):
        return [f"{iid} : ligne {row['n']} en attente d'interprétation (regle_non_validee)"]
    if row.get("method_required") and row["method_required"] not in AVAILABLE_METHODS:
        return [f"{iid} : méthode exigée non disponible"]
    return []


# --------------------------------------------------------------- contenu ----
def reading_rules(reg):
    """Règles de lecture (D8), tirées du registre, sans texte du cahier. « liste_blanche » ne fait
    que filtrer : un identifiant de la liste n'est lisible que publiable de niveau faible à bonne,
    donc jamais s'il est bloqué par le registre, la grille ou une méthode (matchup.ev_observed)."""
    return {"registre_sha256": reg.sha256, "statut_admis": "publiable", "niveaux_admis": list(PUBLIC_LEVELS),
            "lecteurs": {r: {"liste_blanche": sorted(reg.whitelists[r]), "complements": dict(sorted(COMPLEMENTS[r].items()))}
                         for r in READERS}}


def _perimeters(prep):
    return [{"id": sid, "scope": s["scope"], "participations": s["entries"], "matchs": s["matches"],
             "listes_conformes": s["lists"], "sans_pseudonyme": s["anonymous"], "tournois": s["tournaments"],
             "sources": s["sources"], "source_unique": s["single_source"], "refus": s["refusals"]}
            for sid, s in sorted(prep["scopes"].items())]


def _excluded_records(store, prep):
    """{format: {unité: nombre d'enregistrements écartés}} — chaque enregistrement une seule fois,
    quel que soit son nombre de motifs (même population que prepare(), même politique)."""
    pop = population(store, prep["policy"], dataset=prep["dataset"])
    out = {}

    def add(fmt, unit):
        d = out.setdefault(fmt, {"entries": 0, "matches": 0, "lists": 0})
        d[unit] += 1

    for unit in ("entries", "matches"):
        for rid, st in pop[unit].items():
            t = store.get("tournaments", store.get(unit, rid)["tournament_id"]) or {}
            fmt = t.get("format") or "inconnu"
            if not st["counted"]:
                add(fmt, unit)
            elif unit == "entries" and st["deck_reasons"]:
                add(fmt, "lists")
    return {f: out[f] for f in sorted(out)}


def _normalize(items):
    out = []
    for it in items:
        ind = it["indicator"] if isinstance(it, dict) and "indicator" in it and "destination" in it else it
        out.append(copy.deepcopy(ind))
    return out


def _sort_key(ind):
    return (ind["id"], scope_id(ind["scope"]) if isinstance(ind.get("scope"), dict) else "")


def assemble(db_root, index, dataset, indicators=()):
    """(document publiable, document expert, noms) — rien n'est écrit. Lève OutputRefused."""
    db_root = os.path.realpath(db_root)                     # résolu une seule fois, réutilisé partout
    try:
        before = F.db_fingerprint(db_root)                                          # avant toute ouverture
    except F.FingerprintError as e:
        raise OutputRefused([f"dossier de données : {e}"])
    store = Store(db_root)
    try:
        prep = prepare(store, dataset, index=index)                                 # B1
    except PrepareRefused as e:
        raise OutputRefused(["B1 : " + x for x in e.problems])
    except D.DatasetError as e:
        raise OutputRefused([f"B1 : {e}"])
    names = _b2_noms(store, prep["dataset"])                                          # B2
    run = F.inputs(store, index, prep)
    if run["complet"]["meta_db_sha256"] != before:
        raise OutputRefused(["dossier de données modifié pendant le calcul"])
    grid, reg = G.load(), R.load()
    problems, public, expert, seen = [], [], [], set()
    for ind in _normalize(indicators):
        p, _ = validate(ind)
        if p:
            problems += [f"{ind.get('id')} : {x}" for x in p]
            continue
        problems += _b3_rattachement(ind, prep, run)                                   # B3
        key = _sort_key(ind)
        if key in seen:
            problems.append(f"{ind['id']} : en double dans le périmètre {key[1]}")
        seen.add(key)
        ind["inputs"] = dict(ind["inputs"], **run["indicateur"])                       # D3
        rel = ind.get("reliability") or {}
        if ind["status"] == "publiable" and rel.get("level") in PUBLIC_LEVELS:        # destination recalculée
            problems += _b4_jeu(ind, prep["dataset"])                                  # B4
            problems += _blocages(ind, grid, reg)
            public.append(ind)
        else:
            expert.append(ind)
    if problems:
        raise OutputRefused(problems)
    public.sort(key=_sort_key)
    expert.sort(key=_sort_key)
    v = version.info()
    moteur = {"version": v["version"], "canal": v["channel"], "code_sha256": v["code_sha256"]}
    execution = F.sha_obj({"jeu": prep["dataset"], "empreintes": run["complet"],
                           "publiables": public, "experts": expert})
    pub = {"fichier": "meta-stats", "format": FORMAT, "jeu": prep["dataset"], "moteur": moteur,
           "empreintes": dict(run["indicateur"], grille_sha256=run["complet"]["grille_sha256"],
                              registre_sha256=run["complet"]["registre_sha256"]),
           "execution_sha256": execution, "regles_de_lecture": reading_rules(reg), "indicateurs": public}
    exp = {"fichier": "meta-stats-expert", "format": FORMAT, "jeu": prep["dataset"], "moteur": moteur,
           "empreintes": run["complet"], "execution_sha256": execution,
           "fichier_publiable_sha256": hashlib.sha256(serialize(pub).encode("utf-8")).hexdigest(),
           "politique_population": prep["policy"], "population": prep["population"],
           "perimetres": _perimeters(prep), "exclusions": prep["excluded"],
           "enregistrements_exclus": _excluded_records(store, prep),
           "formats_refuses": prep["refused_formats"], "indicateurs": expert}
    return pub, exp, names


# ---------------------------------------------------------------- écriture ----
def out_dir_problem(path):
    """Motif de refus du dossier de sortie (D6), ou None."""
    p = os.path.realpath(path)
    if D.inside_real_db(p):
        return "dossier de sortie dans meta/db"
    if p == REPO_ROOT or p.startswith(REPO_ROOT + os.sep):
        www = os.path.join(REPO_ROOT, "www")
        if p == www or p.startswith(www + os.sep):
            return "dossier de sortie dans www/"
        return "dossier de sortie dans le dépôt (aucune sortie statistique dans le dépôt à l'étape 1)"
    return None


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_temp(out_dir, final, text):
    fd, tmp = tempfile.mkstemp(dir=out_dir, prefix="." + final + ".", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)                       # lisible par l'appli et la vue experte
    return os.path.basename(tmp)


def _rename(src, dst):
    os.replace(src, dst)


def _remove_quiet(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def recover(out_dir, dataset):
    """Reprise après une écriture interrompue : {"etat": "rien" | "terminee" | "annulee", ...}."""
    names = file_names(dataset)
    j = os.path.join(out_dir, names["journal"])
    orphans = sorted(f for f in os.listdir(out_dir) if f.endswith(".tmp")
                     and (f.startswith("." + names["public"] + ".") or f.startswith("." + names["expert"] + ".")))
    if not os.path.exists(j):
        for f in orphans:
            _remove_quiet(os.path.join(out_dir, f))
        return {"etat": "rien", "temporaires_retires": orphans}
    with open(j, encoding="utf-8") as f:
        plan = json.load(f)
    for tmp, final in plan["remplacements"]:
        if os.path.exists(os.path.join(out_dir, tmp)):
            _rename(os.path.join(out_dir, tmp), os.path.join(out_dir, final))
    _fsync_dir(out_dir)
    probs = _b5_relecture(out_dir, dataset, journal_allowed=True)
    ok = not probs and all(
        os.path.exists(os.path.join(out_dir, final))
        and F.file_sha256(os.path.join(out_dir, final)) == plan["empreintes"][final]
        for _, final in plan["remplacements"])
    if not ok:
        for _, final in plan["remplacements"]:
            _remove_quiet(os.path.join(out_dir, final))
    for f in orphans:
        _remove_quiet(os.path.join(out_dir, f))
    os.remove(j)
    _fsync_dir(out_dir)
    return {"etat": "terminee" if ok else "annulee", "problemes": probs}


def write(db_root, index, out_dir, dataset, indicators=(), *, replace=False):
    """Écrit la paire de fichiers ou rien. Rend {"fichiers", "execution_sha256", "empreintes", "reprise"}."""
    why = out_dir_problem(out_dir)
    if why:
        raise OutputRefused([why])
    pub, exp, names = assemble(db_root, index, dataset, indicators)
    os.makedirs(out_dir, exist_ok=True)
    reprise = recover(out_dir, dataset)
    finals = [os.path.join(out_dir, names[k]) for k in ("expert", "public")]
    existing = [os.path.basename(p) for p in finals if os.path.exists(p)]
    if existing and not replace:
        raise OutputRefused([f"fichiers déjà présents, remplacement non demandé : {', '.join(existing)}"])
    texts = {names["public"]: serialize(pub), names["expert"]: serialize(exp)}
    staged = []
    try:
        for final in (names["expert"], names["public"]):
            staged.append((_write_temp(out_dir, final, texts[final]), final))
        plan = {"execution_sha256": pub["execution_sha256"], "remplacements": staged,
                "empreintes": {final: hashlib.sha256(texts[final].encode("utf-8")).hexdigest() for _, final in staged}}
        jt = _write_temp(out_dir, names["journal"], json.dumps(plan, ensure_ascii=False, sort_keys=True))
    except Exception:
        for tmp, _ in staged:
            _remove_quiet(os.path.join(out_dir, tmp))
        raise
    _rename(os.path.join(out_dir, jt), os.path.join(out_dir, names["journal"]))   # publication « en cours »
    _fsync_dir(out_dir)
    for tmp, final in staged:                                                      # expert, puis publiable
        _rename(os.path.join(out_dir, tmp), os.path.join(out_dir, final))
    _fsync_dir(out_dir)
    probs = _b5_relecture(out_dir, dataset, journal_allowed=True)                 # B5
    if probs:
        for final in finals:
            _remove_quiet(final)
        _remove_quiet(os.path.join(out_dir, names["journal"]))
        _fsync_dir(out_dir)
        raise OutputRefused(["B5 : " + x for x in probs])
    os.remove(os.path.join(out_dir, names["journal"]))                             # point de validation
    _fsync_dir(out_dir)
    return {"fichiers": [names["public"], names["expert"]], "execution_sha256": pub["execution_sha256"],
            "empreintes": {f: F.file_sha256(os.path.join(out_dir, f)) for f in (names["public"], names["expert"])},
            "reprise": reprise}
