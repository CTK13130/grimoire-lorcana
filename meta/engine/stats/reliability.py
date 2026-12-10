"""Moteur de fiabilité et de refus (étape 1, palier B, tâche B5).

Cahier rev 84, « Règles de fiabilité » (règles générales et tableau), « Format standard d'un
indicateur », « Population analysable », « Formules statistiques > Intervalle », et décisions
validées le 10 décembre (A1 à A9, P1 à P3).

evaluate(draft, prep) transforme le projet d'un module en indicateur final au format commun
(indicator.py) et dit à quel fichier il est destiné. Ordre de priorité (P1) — une règle propre à
une ligne de grille prime toujours sur une règle générale :
  1. refus obligatoires : mélange de périmètres sans pondération ; période de méta inconnue
     pour plus de 10 % des données du format ; « non classé » présenté comme un archétype.
     (Données test, simulation ou reference dans un fichier publié : contrôle à l'écriture,
     public_problems ci-dessous.)
  2. identifiant inconnu, ou sans ligne de grille (« Sans ligne dans ce tableau, un indicateur
     n'est pas publié ») ;
  3. conditions « Refus si » de la ligne (renvois compris), toutes évaluées AVANT tout
     classement (correction du 10 décembre). Une condition est évaluée par le moteur quand ses
     données sont dans l'indicateur (grille, `evaluation`) : valeur 0 ou 1, grappes effectives
     (G_T^eff, G_P^eff) sous 5, personnes effectives d'un côté sous 5, effectif minimum de la
     ligne sous un seuil ; le module ne peut alors pas y répondre. Sinon le module répond vrai,
     faux, ou None (non calculable). Une condition vraie refuse ; une condition sans réponse
     (condition_non_evaluee) ou non calculable (condition_non_calculable) bloque aussi : elle
     n'est jamais tenue pour fausse, et ne peut donc jamais mener à un classement anecdotique.
     Les remarques qui changent le statut ou le niveau suivent la même règle ;
  4. méthode exigée non disponible (A8 : sélection BY, lignes 12 et 18) ;
  5. exploratoire (ligne ou module exploratoire, ou remarque « exploratoire » remplie) : pas de
     niveau, vue experte ; puis, pour une ligne dont l'interprétation n'est pas validée (ligne 20 :
     « Toutes les cases utilisées au moins F », « Celle des cases »), refus regle_non_validee :
     aucun classement ni publication automatique ;
  6. anecdotique (A1) : effectif minimum ou diversité sous le seuil de F, ou remarque
     « anecdotique » remplie (« moins de 5 nuls ») : statut publiable, niveau anecdotique (P2),
     valeur en effectifs seuls, vue experte seulement, jamais au Coach ;
  7. niveau F, M ou B = le plus bas des critères de la ligne, puis plafonds : protocole non passé
     (statut de couverture non_demontree : largeur non appliquée, « faible » au plus), source
     unique (« moyenne » au plus), plus de 10 % sans pseudonyme (« faible » au plus), personne au-
     delà de 25 % des observations (A4 : pas de M ni de B), remarque « au plus F » remplie.
Comparaisons exactes, en fractions : « au moins » inclut la borne ; « au-delà de » l'exclut.
Destination : meta-stats.json (ou son équivalent suffixé pour un jeu non réel) seulement pour un
publiable de niveau faible à bonne ; tout le reste va dans meta-stats-expert.json. L'écriture des
fichiers appartient au palier C.
"""
import functools
from fractions import Fraction

from .. import version
from . import grid as G
from . import registry as R
from .indicator import LEVELS, MODULES, NATURES, RANK, REFUSAL_CODES, base_id, validate
from .keys import is_archetype
from .sample import parse
from .scope import mixing

ENGINE_KINDS = ("valeur_0_ou_1", "grappes_effectives_lt", "personnes_par_cote_lt", "effectif_lt")

AVAILABLE_METHODS = frozenset()            # aucune méthode de l'étape 3 n'est disponible ni validée
COVERAGE = "non_demontree"                 # aucun passage du protocole de simulation enregistré
DIVERSITY_ROLES = {"defaut": ("G_T_eff", "G_P_eff"), "tournois": ("G_T_eff",), "personnes": ("G_P_eff",)}
CONCENTRATION_MAX = Fraction(1, 4)
ANONYMOUS_MAX = Fraction(1, 10)
PUBLIC_LEVELS = ("faible", "moyenne", "bonne")


class DraftError(ValueError):
    """Projet d'indicateur mal formé (erreur de programmation d'un module)."""


class IndicatorInvalid(ValueError):
    def __init__(self, problems):
        self.problems = problems
        super().__init__("indicateur invalide :\n- " + "\n- ".join(problems))


@functools.lru_cache(maxsize=1)
def _engine():
    i = version.info()
    return {"version": i["version"], "channel": i["channel"], "code_sha256": i["code_sha256"]}


def _inputs(grid, reg, extra):
    out = {"moteur": _engine(), "grille_sha256": grid.sha256, "registre_sha256": reg.sha256}
    out.update(extra or {})
    return out


def _level(value, th):
    """Niveau atteint par une valeur sur des seuils {F, M, B} (« au moins ») ; None sous F."""
    if value is None:
        return None
    for lvl, key in (("bonne", "B"), ("moyenne", "M"), ("faible", "F")):
        if value >= G.number(th[key]):
            return lvl
    return None


def _check_draft(d):
    need = ("id", "name", "estimand", "nature", "method", "scope_ids", "sample", "counts", "value", "answers")
    miss = [k for k in need if k not in d]
    if miss:
        raise DraftError(f"projet incomplet : {miss}")
    if d["nature"] not in NATURES:
        raise DraftError(f"nature inconnue : {d['nature']!r}")
    if not d["scope_ids"]:
        raise DraftError("au moins un périmètre")
    c = d["counts"]
    if not (isinstance(c, dict) and set(c) == {"effectif", "sur"}):
        raise DraftError("counts : {effectif, sur}")
    if not isinstance(d["answers"], dict) or not all(v is None or isinstance(v, bool) for v in d["answers"].values()):
        raise DraftError("answers : {code de condition: vrai, faux ou None (non calculable)}")
    for k in d.get("components") or []:
        if k is not None and k not in LEVELS:
            raise DraftError(f"niveau de composant inconnu : {k!r}")


class _Ctx:
    def __init__(self, draft, prep, grid, reg):
        self.d, self.prep, self.grid, self.reg = draft, prep, grid, reg
        self.scopes = [prep["scopes"][s] for s in draft["scope_ids"]]
        self.single = self.scopes[0] if len(set(draft["scope_ids"])) == 1 else None
        fmt = self.single["scope"]["format"] if self.single else None
        empty = {"entries": {}, "matches": {}, "lists": {}}
        self.excluded = prep["excluded"].get(fmt, empty) if fmt else empty
        self.sources = sorted({x for s in self.scopes for x in s["sources"]})
        self.mentions = list(draft.get("mentions") or [])

    def base(self, status, value, reliability, extra=None):
        d = self.d
        m = d["method"]
        ind = {"id": d["id"], "module": MODULES[d["id"].split(".")[0]], "name": d["name"], "value": value,
               "estimand": d["estimand"], "nature": d["nature"], "status": status, "interval": None, "bounds": None,
               "sample": d["sample"], "excluded": self.excluded,
               "scope": self.single["scope"] if self.single else None, "sources": self.sources,
               "method": {"code": m["code"], "description": m["description"], "mentions": self.mentions},
               "reliability": reliability, "inputs": _inputs(self.grid, self.reg, d.get("inputs"))}
        if extra:
            ind.update(extra)
        return ind


def _finish(ind, destination):
    problems, warnings = validate(ind)
    if problems:
        raise IndicatorInvalid(problems)
    return {"indicator": ind, "destination": destination, "warnings": warnings}


def _condition(c, d):
    """(vrai | faux, None) si la condition est évaluée ; (None, code de refus) sinon."""
    ev = c["evaluation"]
    if ev["kind"] == "module":
        if c["code"] not in d["answers"]:
            return None, "condition_non_evaluee"
        v = d["answers"][c["code"]]
        return (None, "condition_non_calculable") if v is None else (v, None)
    if ev["kind"] not in ENGINE_KINDS:
        raise G.GridError(f"évaluation inconnue : {ev['kind']}")
    if c["code"] in d["answers"]:
        raise DraftError(f"{c['code']} est évaluée par le moteur à partir de l'indicateur : le module n'y répond pas")
    sample = d["sample"]
    if ev["kind"] == "valeur_0_ou_1":
        try:
            x = Fraction(d["value"])
        except (TypeError, ValueError, ZeroDivisionError):
            return None, "condition_non_calculable"
        return (x in (0, 1), None) if 0 <= x <= 1 else (None, "condition_non_calculable")
    if ev["kind"] == "grappes_effectives_lt":
        g = [parse(sample.get(k)) for k in ("G_T_eff", "G_P_eff")]
        return (None, "condition_non_calculable") if None in g else (any(x < ev["seuil"] for x in g), None)
    if ev["kind"] == "personnes_par_cote_lt":
        roles = sample.get("G_P_eff_par_role") or {}
        g = [parse(v) for v in roles.values()]
        if len(g) != 2 or None in g:                       # « d'un côté » : exactement deux côtés
            return None, "condition_non_calculable"
        return any(x < ev["seuil"] for x in g), None
    e = d.get("effectif_minimum")                          # effectif_lt
    return (None, "condition_non_calculable") if e is None else (Fraction(e) < ev["seuil"], None)


def _refuse(ctx, code, message=None, condition=None):
    r = {"code": code, "message": message or REFUSAL_CODES[code], "missing": ctx.d.get("missing")}
    if condition:
        r["condition"] = condition
    return _finish(ctx.base("refus", None, None, {"refusal": r}), "expert")


def evaluate(draft, prep, *, grid=None, registry=None):
    """{"indicator": indicateur final, "destination": "public" | "expert", "warnings": [...]}."""
    grid = grid or G.load()
    reg = registry or R.load()
    _check_draft(draft)
    try:
        ctx = _Ctx(draft, prep, grid, reg)
    except KeyError as e:
        raise DraftError(f"périmètre inconnu du socle : {e}")
    if base_id(draft["id"]).split(".")[0] not in MODULES:
        raise DraftError(f"identifiant hors modules : {draft['id']}")
    d, sample = draft, draft["sample"]

    # 1. refus obligatoires
    mix = mixing([s["scope"] for s in ctx.scopes])
    if mix:
        return _refuse(ctx, mix[0], f"{REFUSAL_CODES[mix[0]]} : " + ", ".join(sorted(set(draft["scope_ids"]))))
    if "periode_inconnue" in ctx.single["refusals"]:
        det = ctx.prep["refused_formats"][ctx.single["scope"]["format"]]["detail"]
        txt = " ; ".join(f"{u} {v['inconnues']} sur {v['total']}" for u, v in sorted(det.items()))
        return _refuse(ctx, "periode_inconnue", f"{REFUSAL_CODES['periode_inconnue']} ({txt})")
    for k in d.get("archetypes") or []:
        if not is_archetype(k):
            return _refuse(ctx, "non_classe_comme_archetype")

    # 2. registre et grille
    info = reg.get(d["id"])
    if info is None:
        return _refuse(ctx, "identifiant_inconnu", f"{REFUSAL_CODES['identifiant_inconnu']} : {base_id(d['id'])}")
    status = reg.effective_status(d["id"], grid)
    if status == "non_publiable":
        return _refuse(ctx, "sans_ligne_de_grille")
    row = grid.rows[info["grid_row"]]

    # 3. conditions de la ligne : toutes évaluées avant tout classement
    conds = grid.conditions(row)
    known = {c["code"] for c in conds}
    stray = sorted(set(d["answers"]) - known)
    if stray:
        raise DraftError(f"réponses à des conditions qui ne sont pas celles de la ligne {row['n']} : {stray}")
    results = {}
    for c in conds:
        val, why = _condition(c, d)
        if why:
            by = "le module" if c["evaluation"]["kind"] == "module" else "le moteur"
            return _refuse(ctx, why, f"{REFUSAL_CODES[why]} ({by}) : ligne {row['n']}, « {c['texte']} »", c["code"])
        results[c["code"]] = val
    for c in conds:
        if c["effet"] == "refus" and results[c["code"]]:
            return _refuse(ctx, "condition_de_ligne", f"Ligne {row['n']} ({row['label']}) : « {c['texte']} »",
                           c["code"])
    remark = {c["effet"]: results[c["code"]] for c in conds if c["effet"] != "refus"}

    # 4. méthode exigée
    if row["method_required"] and row["method_required"] not in AVAILABLE_METHODS:
        return _refuse(ctx, "methode_non_disponible",
                       f"Méthode non disponible : sélection de Benjamini–Yekutieli exigée par la ligne {row['n']} "
                       f"({row['label']}), prévue à l'étape 3 et non encore validée")

    # 5. exploratoire
    if status == "exploratoire" or remark.get("exploratoire"):
        if d["value"] is None:
            raise DraftError("un exploratoire a une valeur")
        ctx.mentions.append("Exploratoire : vue experte seulement, jamais transmis au Coach")
        return _finish(ctx.base("exploratoire", d["value"], None), "expert")
    if row.get("interpretation_en_attente"):
        return _refuse(ctx, "regle_non_validee",
                       f"Ligne {row['n']} ({row['label']}) : « {row['interpretation_en_attente']} » — interprétation "
                       "en attente de validation, aucun classement automatique")

    # critères de la ligne (ordre fixe : minimums, diversité)
    criteria = []
    mn = row["minimums"]
    if mn["kind"] == "effectif":
        if d.get("effectif_minimum") is None:
            return _refuse(ctx, "condition_non_evaluee", "Effectif minimum de la ligne non fourni", "minimums")
        lv = _level(Fraction(d["effectif_minimum"]), mn)
        criteria.append(("minimums", lv, f"Effectif : {d['effectif_minimum']} {mn['unit']} "
                                         f"(F {mn['F']}, M {mn['M']}, B {mn['B']})"))
    elif mn["kind"] == "composants_au_moins_F":
        comps = d.get("components")
        if not comps:
            return _refuse(ctx, "condition_non_evaluee", "Niveaux des composants non fournis", "minimums")
        lv = min(comps, key=lambda x: -1 if x in (None, "anecdotique") else RANK[x])
        lv = None if lv in (None, "anecdotique") else lv
        criteria.append(("minimums", lv, "Composants au moins « faible » : " + ", ".join(str(c) for c in comps)))
    dv = row.get("diversity") or {}
    if dv.get("kind") in DIVERSITY_ROLES:
        lvls = []
        for key in DIVERSITY_ROLES[dv["kind"]]:
            lvls.append(_level(parse(sample[key]), dv))
        lv = None if any(v is None for v in lvls) else min(lvls, key=lambda x: RANK[x])
        shown = ", ".join(f"{k} = {sample[k]}" for k in DIVERSITY_ROLES[dv["kind"]])
        criteria.append(("diversite", lv, f"Diversité : {shown} (F {dv['F']}, M {dv['M']}, B {dv['B']})"))
    elif dv.get("kind") == "renvoi":
        comps = d.get("components")
        if not comps:
            return _refuse(ctx, "condition_non_evaluee", "Diversité des composants non fournie", "diversite")
        lv = None if any(c in (None, "anecdotique") for c in comps) else min(comps, key=lambda x: RANK[x])
        criteria.append(("diversite", lv, "Diversité : celle des composants"))

    # 6. anecdotique
    if remark.get("anecdotique") or any(lv is None for _, lv, _ in criteria):
        why = [lab for _, lv, lab in criteria if lv is None]
        if remark.get("anecdotique"):
            why.append(next(c["texte"] for c in conds if c["effet"] == "anecdotique"))
        ctx.mentions.append("Effectifs seuls, sans pourcentage ni intervalle : " + " ; ".join(why))
        crit = [{"criterion": c, "level": lv or "anecdotique", "label": lab, "determinant": lv is None}
                for c, lv, lab in criteria]
        if remark.get("anecdotique"):
            crit.append({"criterion": "remarque", "level": "anecdotique", "determinant": True,
                         "label": "Ligne " + str(row["n"]) + " : « "
                                  + next(c["texte"] for c in conds if c["effet"] == "anecdotique") + " »"})
        rel = {"level": "anecdotique", "criteria": crit}
        return _finish(ctx.base("publiable", dict(d["counts"]), rel), "expert")

    # 7. niveau et plafonds
    caps = [("largeur", "faible", "Largeur non évaluée : statut de couverture non_demontree (protocole de simulation "
                                  "non passé), « faible » au plus")]
    ctx.mentions.append("Couverture non démontrée")
    if ctx.single["single_source"]:
        caps.append(("source_unique", "moyenne", "Source unique : « moyenne » au plus"))
        ctx.mentions.append("Source unique")
    anon = parse(sample["part_sans_pseudonyme"])
    if anon is None:                                       # plafond indéterminable : jamais tenu pour respecté
        return _refuse(ctx, "condition_non_calculable", "Condition non calculable (le moteur) : part de "
                       "participations sans pseudonyme du périmètre inconnue, plafond « au-delà de 10 % » "
                       "indéterminable", "sans_pseudonyme")
    if sample["sans_pseudonyme"]:
        ctx.mentions.append(f"{sample['sans_pseudonyme']} participation(s) sans pseudonyme stable, comptée(s) "
                            "chacune comme une personne distincte")
    if anon is not None and anon > ANONYMOUS_MAX:
        caps.append(("sans_pseudonyme", "faible", f"Participations sans pseudonyme : {sample['part_sans_pseudonyme']}, "
                                                  "au-delà de 10 % : « faible » au plus"))
        ctx.mentions.append("Plus de 10 % de participations sans pseudonyme stable : dépendance par personne jugée "
                            "incomplète")
    top = parse(sample["part_premiere_personne"])
    if row["concentration_25"] and top is not None and top > CONCENTRATION_MAX:
        caps.append(("concentration", "faible", f"Une personne au-delà de 25 % des observations "
                                                f"({sample['part_premiere_personne']}) : ni M ni B"))
    if remark.get("plafond_F"):
        caps.append(("remarque", "faible", "Ligne " + str(row["n"]) + " : « "
                     + next(c["texte"] for c in conds if c["effet"] == "plafond_F") + " »"))
    all_c = criteria + caps
    level = min((lv for _, lv, _ in all_c), key=lambda x: RANK[x])
    crit = []
    for c, lv, lab in all_c:
        item = {"criterion": c, "level": lv, "label": lab, "determinant": lv == level}
        if c == "largeur":
            item["statut_couverture"] = COVERAGE
        crit.append(item)
    rel = {"level": level, "criteria": crit}
    return _finish(ctx.base("publiable", d["value"], rel), "public" if level in PUBLIC_LEVELS else "expert")


def public_problems(indicator, file_dataset):
    """Contrôle à l'écriture d'un fichier « publiable » (meta-stats.json pour le jeu real, ou son
    équivalent suffixé pour un jeu non réel) : liste vide si l'indicateur peut y figurer."""
    out = []
    rel = indicator.get("reliability") or {}
    if indicator.get("status") != "publiable" or rel.get("level") not in PUBLIC_LEVELS:
        out.append("seuls les publiables de niveau faible à bonne vont dans le fichier publiable")
    ds = (indicator.get("scope") or {}).get("dataset")
    if ds == "reference" or file_dataset == "reference":
        out.append(REFUSAL_CODES["donnees_non_reelles"])
    elif ds != file_dataset:
        out.append(f"jeu de l'indicateur ({ds}) différent de celui du fichier ({file_dataset})")
    return out
