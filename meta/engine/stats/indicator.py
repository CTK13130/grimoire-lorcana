"""Format commun d'un indicateur et d'un refus (étape 1, palier B, tâche B1).

Cahier rev 84, « Format standard d'un indicateur ». Champs, dans cet ordre :
  id, module, name, value, estimand, nature, status, interval, bounds, sample, excluded, scope,
  sources, method, reliability, inputs
Un refus suit le même format, avec value: null, et porte en plus `refusal` (son motif et les
effectifs qui manquaient).

Décisions validées le 10 décembre :
  A2  le refus est un STATUT (status = "refus") : value null, motif obligatoire, pas de niveau
      (reliability null). Le niveau « refus » n'est jamais porté par un indicateur.
  A3/P2  trois statuts seulement (publiable, exploratoire, refus). L'anecdotique est un
      publiable de niveau « anecdotique » : valeur en effectifs {"effectif", "sur"}, sans
      pourcentage ni intervalle, réservé à meta-stats-expert.json, jamais au Coach.
  A5  l'échantillon porte aussi le nombre de listes et la part sans pseudonyme ; aucun nom,
      aucun pseudonyme, aucune clé de personne dans un indicateur.
  A7/P3  « garanti », « garantie », « garantis », « garanties » (mots entiers, sans distinction
      de majuscules) sont interdits dans les textes destinés à l'utilisateur (USER_TEXTS). Les
      champs techniques sont validés par vocabulaire ou par format, jamais fouillés mot à mot ;
      un identifiant de source qui contient un de ces mots est signalé (warnings), sans blocage.
Étape 1 : aucun intervalle n'est calculé (interval toujours null) ; un intervalle sans statut
de couverture serait refusé ; un exploratoire n'a pas de niveau.

Emplacements (format standard du cahier, sans champ ajouté) :
  - reliability = {level, criteria} : « refus, anecdotique, faible, moyenne ou bonne, avec les
    critères qui ont fixé le niveau ». Chaque critère : {criterion, level, label, determinant} ;
    le critère « largeur » porte aussi le statut de couverture (`statut_couverture`), puisque
    c'est lui qui décide si la largeur s'applique (« Largeur : critère appliqué seulement si le
    statut de couverture est verifiee_scenarios ; sinon niveau plafonné à F »). Le cahier range
    le statut de couverture dans `interval` ; à l'étape 1 aucun intervalle n'existe (interval
    null), et il n'est donc enregistré que là où il agit, dans ce critère.
  - method = {code, description, mentions} : le cahier cite `method` sans le détailler et exige
    des mentions sans leur donner de champ (« Mention « couverture non démontrée » », « Mention
    « intervalle prudent » », participation sans pseudonyme : « l'indicateur le mentionne »,
    exploratoire « avec son avertissement »). Les mentions sont du texte destiné à
    l'utilisateur ; elles ne portent aucune décision (le statut et le niveau sont ailleurs).
validate(ind) -> (problèmes bloquants, signalements). Ne modifie rien.
"""
import re

from .scope import DIMENSIONS, MIXING

FIELDS = ("id", "module", "name", "value", "estimand", "nature", "status", "interval", "bounds", "sample",
          "excluded", "scope", "sources", "method", "reliability", "inputs")
REFUSAL_FIELDS = FIELDS + ("refusal",)
STATUSES = ("publiable", "exploratoire", "refus")
NATURES = ("observe", "modelise", "hypothese")
LEVELS = ("anecdotique", "faible", "moyenne", "bonne")
RANK = {"anecdotique": 0, "faible": 1, "moyenne": 2, "bonne": 3}
COVERAGE = ("verifiee_scenarios", "prudente", "non_demontree")
SCALES = ("logit", "log", "directe")
MODULES = {"meta": 1, "deck": 2, "arch": 3, "matchup": 4, "perf": 5, "evo": 6}
UNITS = ("matchs", "participations", "listes")

REFUSAL_CODES = {
    "donnees_non_reelles": "données test, simulation ou reference dans un indicateur publié",
    **{v: f"mélange sans pondération explicite ({k})" for k, v in MIXING.items()},
    "non_classe_comme_archetype": "archétype « non classé » présenté comme un archétype",
    "periode_inconnue": "période de méta inconnue pour plus de 10 % des données",
    "identifiant_inconnu": "identifiant absent du registre des indicateurs",
    "sans_ligne_de_grille": "sans ligne dans la grille de fiabilité, un indicateur n'est pas publié",
    "condition_de_ligne": "condition de refus de la ligne de grille remplie",
    "condition_non_evaluee": "condition de la ligne de grille sans réponse",
    "condition_non_calculable": "condition de la ligne de grille non calculable avec les données disponibles",
    "methode_non_disponible": "méthode non disponible",
    "regle_non_validee": "règle de la grille dont l'interprétation n'est pas validée",
}

ID_RE = re.compile(r"^(meta|deck|arch|matchup|perf|evo)\.[a-z_]+(\[[^\[\]]+\])*$")
CODE_RE = re.compile(r"^[a-z][a-z0-9_.-]*$")
SOURCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
FRACTION_RE = re.compile(r"^(0|[1-9]\d*)(/[1-9]\d*)?$")
FORBIDDEN_RE = re.compile(r"(?<!\w)garanti(?:e|s|es)?(?!\w)", re.IGNORECASE)
PERSON_RE = re.compile(r"(?<![0-9a-z])p_[0-9a-f]{16}(?![0-9a-f])|sans_pseudonyme:")
SAMPLE_KEYS = ("unite", "observations", "matchs", "participations", "listes", "tournois", "personnes_distinctes",
               "G_T_eff", "G_P_eff", "G_P_eff_par_role", "part_premiere_personne", "participations_perimetre",
               "sans_pseudonyme", "part_sans_pseudonyme")
CRITERION_KEYS = {"criterion", "level", "label", "determinant"}
USER_TEXTS = ("name", "estimand", "method.description", "method.mentions", "refusal.message",
              "reliability.criteria.label")


def base_id(iid):
    """Identifiant sans les indices entre crochets : perf.wr[A] -> perf.wr."""
    return iid.split("[", 1)[0] if isinstance(iid, str) else iid


def user_texts(ind):
    """[(chemin, texte)] des textes destinés à l'utilisateur."""
    out = [("name", ind.get("name")), ("estimand", ind.get("estimand"))]
    m = ind.get("method") or {}
    out.append(("method.description", m.get("description")))
    out += [(f"method.mentions[{i}]", t) for i, t in enumerate(m.get("mentions") or [])]
    if ind.get("refusal"):
        out.append(("refusal.message", ind["refusal"].get("message")))
    for i, c in enumerate((ind.get("reliability") or {}).get("criteria") or []):
        out.append((f"reliability.criteria[{i}].label", c.get("label")))
    return [(p, t) for p, t in out if isinstance(t, str)]


def _strings(obj, path=""):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from _strings(v, f"{path}[{i}]")


def _is_frac(v, allow_none=True):
    return (v is None and allow_none) or (isinstance(v, str) and bool(FRACTION_RE.match(v)))


def _check_sample(s, p):
    if not isinstance(s, dict):
        return p.append("sample : objet attendu")
    if set(s) != set(SAMPLE_KEYS):
        p.append(f"sample : clés attendues {sorted(SAMPLE_KEYS)}, reçu {sorted(s)}")
        return
    if s["unite"] not in UNITS:
        p.append(f"sample.unite inconnue : {s['unite']!r}")
    for k in ("observations", "participations", "listes", "tournois", "personnes_distinctes"):
        if not (isinstance(s[k], int) and not isinstance(s[k], bool) and s[k] >= 0):
            p.append(f"sample.{k} : entier positif ou nul attendu")
    for k in ("participations_perimetre", "sans_pseudonyme"):
        if s[k] is not None and not (isinstance(s[k], int) and not isinstance(s[k], bool) and s[k] >= 0):
            p.append(f"sample.{k} : entier positif ou nul, ou null (non calculable)")
    if s["matchs"] is not None and not (isinstance(s["matchs"], int) and s["matchs"] >= 0):
        p.append("sample.matchs : entier positif ou nul, ou null")
    for k in ("G_T_eff", "G_P_eff", "part_premiere_personne", "part_sans_pseudonyme"):
        if not _is_frac(s[k]):
            p.append(f"sample.{k} : fraction exacte « p/q » attendue")
    if not isinstance(s["G_P_eff_par_role"], dict) or not all(_is_frac(v) for v in s["G_P_eff_par_role"].values()):
        p.append("sample.G_P_eff_par_role : {rôle: fraction} attendu")


def validate(ind):
    """(problèmes, signalements) : un problème rend l'indicateur invalide ; un signalement non."""
    p, w = [], []
    if not isinstance(ind, dict):
        return ["indicateur : objet attendu"], w
    st = ind.get("status")
    expected = REFUSAL_FIELDS if st == "refus" else FIELDS
    if set(ind) != set(expected):
        miss, extra = sorted(set(expected) - set(ind)), sorted(set(ind) - set(expected))
        p.append(f"champs : manquants {miss}, inconnus {extra}")
        return p, w
    if not (isinstance(ind["id"], str) and ID_RE.match(ind["id"])):
        p.append(f"id invalide : {ind['id']!r}")
    elif MODULES[ind["id"].split(".")[0]] != ind["module"]:
        p.append(f"module {ind['module']!r} incohérent avec l'identifiant {ind['id']}")
    if st not in STATUSES:
        p.append(f"status inconnu : {st!r}")
    if ind["nature"] not in NATURES:
        p.append(f"nature inconnue : {ind['nature']!r}")
    for k in ("name", "estimand"):
        if not (isinstance(ind[k], str) and ind[k].strip()):
            p.append(f"{k} : texte non vide attendu")
    # intervalle : jamais sans statut de couverture ; aucun à l'étape 1
    iv = ind["interval"]
    if iv is not None:
        if not isinstance(iv, dict) or iv.get("coverage") not in COVERAGE:
            p.append("intervalle sans statut de couverture")
        p.append("aucun intervalle n'est calculé à l'étape 1")
    if ind["bounds"] is not None:
        p.append("aucune borne partielle n'est calculée à l'étape 1")
    # statut, valeur, niveau
    rel = ind["reliability"]
    if st == "refus":
        if ind["value"] is not None:
            p.append("un refus a une valeur vide (value: null)")
        if rel is not None:
            p.append("un refus ne porte pas de niveau")
        r = ind["refusal"]
        if not isinstance(r, dict) or r.get("code") not in REFUSAL_CODES:
            p.append(f"refus : motif obligatoire, parmi {sorted(REFUSAL_CODES)}")
        else:
            if not (isinstance(r.get("message"), str) and r["message"].strip()):
                p.append("refus : texte du motif obligatoire")
            if set(r) - {"code", "message", "missing", "condition"}:
                p.append(f"refus : clés inconnues {sorted(set(r) - {'code', 'message', 'missing', 'condition'})}")
    elif st == "exploratoire":
        if rel is not None:
            p.append("un exploratoire n'a pas de niveau")
        if ind["value"] is None:
            p.append("un exploratoire a une valeur")
    elif st == "publiable":
        if not isinstance(rel, dict) or rel.get("level") not in LEVELS:
            p.append(f"un publiable a un niveau parmi {LEVELS}")
        else:
            if set(rel) != {"level", "criteria"}:
                p.append("reliability : clés attendues level et criteria (niveau et critères qui l'ont fixé)")
            crit = rel.get("criteria")
            if not isinstance(crit, list) or not crit:
                p.append("reliability.criteria : liste non vide attendue")
            else:
                for c in crit:
                    if not isinstance(c, dict) or not CRITERION_KEYS <= set(c) or set(c) - CRITERION_KEYS - {"statut_couverture"}:
                        p.append("reliability.criteria : {criterion, level, label, determinant[, statut_couverture]}")
                        break
                    if "statut_couverture" in c and c["statut_couverture"] not in COVERAGE:
                        p.append("reliability.criteria : statut de couverture inconnu")
                    if c["level"] not in LEVELS:
                        p.append(f"reliability.criteria : niveau inconnu {c['level']!r}")
                else:
                    det = [c for c in crit if c["determinant"] is True]
                    if not det or any(c["level"] != rel["level"] for c in det):
                        p.append("reliability.criteria : au moins un critère déterminant, au niveau retenu")
            if rel["level"] == "anecdotique":
                v = ind["value"]
                if not (isinstance(v, dict) and set(v) == {"effectif", "sur"}
                        and all(isinstance(v[k], int) and v[k] >= 0 for k in v)):
                    p.append("un anecdotique a une valeur en effectifs {effectif, sur}, sans pourcentage")
            elif ind["value"] is None:
                p.append("un publiable a une valeur")
    if ind["sample"] is not None:
        _check_sample(ind["sample"], p)
    elif st != "refus":
        p.append("sample obligatoire hors refus")
    ex = ind["excluded"]
    if not (isinstance(ex, dict) and all(isinstance(d, dict) and all(isinstance(n, int) for n in d.values())
                                         for d in ex.values())):
        p.append("excluded : {unité: {motif: effectif}} attendu")
    sc = ind["scope"]
    if sc is None:
        if st != "refus":
            p.append("scope obligatoire hors refus")
    elif not (isinstance(sc, dict) and set(sc) == set(DIMENSIONS)):
        p.append(f"scope : dimensions attendues {DIMENSIONS}")
    if not (isinstance(ind["sources"], list) and all(isinstance(x, str) and SOURCE_RE.match(x) for x in ind["sources"])):
        p.append("sources : liste d'identifiants de sources attendue")
    m = ind["method"]
    if not (isinstance(m, dict) and set(m) == {"code", "description", "mentions"} and isinstance(m["code"], str)
            and CODE_RE.match(m["code"]) and isinstance(m["description"], str)
            and isinstance(m["mentions"], list) and all(isinstance(x, str) for x in m["mentions"])):
        p.append("method : {code, description, mentions} attendu")
    if not isinstance(ind["inputs"], dict):
        p.append("inputs : objet attendu")
    # A7 : textes destinés à l'utilisateur
    for path, text in user_texts(ind):
        if FORBIDDEN_RE.search(text):
            p.append(f"{path} : mot interdit (« garanti ») dans un texte destiné à l'utilisateur")
    # P3 : champ technique, signalé sans blocage
    for x in ind["sources"] if isinstance(ind["sources"], list) else []:
        if isinstance(x, str) and FORBIDDEN_RE.search(x.replace("-", " ").replace("_", " ")):
            w.append(f"sources : l'identifiant technique {x!r} contient le mot « garanti » (signalé, non bloquant)")
    # A5 : aucune clé de personne, aucun pseudonyme
    for path, text in _strings(ind):
        if PERSON_RE.search(text):
            p.append(f"{path} : clé de personne ou pseudonyme dans un indicateur")
    return p, w
