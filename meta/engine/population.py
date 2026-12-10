"""Population analysable : point de connexion entre les données brutes et le futur moteur
statistique (corrections C5, C6 et S5 ; étape 0). Ce module ne calcule AUCUNE statistique : il dit
seulement quels enregistrements peuvent être comptés, et pourquoi les autres sont écartés.

Jeu de données (étape 0) : population(store, dataset=...) exige le jeu attendu. Si le dossier
déclare un autre jeu (ou aucun), l'appel échoue au lieu de rendre des données : des données de
test, de simulation ou de référence ne peuvent pas être lues comme des données réelles.

Règles par défaut (DEFAULT_POLICY) :
  participation comptée si :
    - elle est du jeu du dossier, active (pas absorbée par une fusion) et son tournoi est actif
      (ni fusionné, ni en attente de validation) ;
    - son tournoi a un format analysable (core ou infinity) et une période connue et vérifiée
      (étape 0 : jamais rangé d'office dans la dernière période connue, voir periods.py) ;
    - elle n'est pas un doublon possible encore en attente de décision (S5) ;
    - elle n'est pas contestée (C5) — sinon exclue par défaut, ou gardée avec le drapeau
      « contested » si la politique le demande.
  liste utilisable pour les analyses de decks / performances par deck si la participation est
  comptée ET sa liste est conforme (C6). Une liste reçue mais non conforme n'est jamais
  utilisée comme deck valide.
  tournoi contesté (P5) : une contestation ouverte sur la date, le nombre de joueurs ou la
  structure exclut toutes ses participations et ses matchs (motif tournament_contested, même
  politique que C5) ; une contestation sur le pays, l'organisateur ou un identifiant externe est
  seulement signalée (drapeau tournament_flagged).
  tournoi rejeté (import erroné, statut définitif) : toutes ses participations et tous ses matchs
  sont exclus (motif tournament_rejected), quelle que soit la politique ; aucune option ne les
  réintègre.
  match compté si : du jeu du dossier, actif, tournoi actif avec période, résultat joué (`played` :
  ni abandon, ni forfait, ni exemption, ni inconnu, ni pénalité, ni nul volontaire ou non précisé),
  non contesté, et ses deux participations sont comptées. Un nul joué est compté et marqué
  « draw_played » (à publier à part, jamais dans un taux de victoire).

Chaque exclusion est motivée ; summary() donne les effectifs par motif.
"""
from . import periods as P
from .dataset import require_dataset

DEFAULT_POLICY = {
    "exclude_possible_duplicates": True,
    "exclude_contested": True,
}

REASONS = {
    "inactive": "enregistrement absorbé par une fusion",
    "tournament_not_active": "tournoi fusionné ou en attente de validation",
    "possible_duplicate": "doublon possible en attente de décision",
    "contested": "donnée contestée",
    "no_deck": "aucune liste reçue",
    "deck_incomplete": "liste incomplète (cartes inconnues)",
    "deck_not_conform": "liste non conforme",
    "not_played": "match non joué (abandon, forfait, exemption ou inconnu)",
    "intentional_draw": "nul volontaire",
    "draw_unspecified": "nul que la source ne précise pas (joué ou volontaire)",
    "penalty": "match perdu sur pénalité signalée",
    "entry_excluded": "une des participations est écartée",
    "dataset_mismatch": "enregistrement d'un autre jeu de données que le dossier",
    "format_other": "tournoi de format « other » (ni Core ni Infinity)",
    "no_period": "tournoi sans période de méta connue",
    "period_unverified": "période non vérifiée (tournoi postérieur à la limite de vérification du format)",
    "tournament_contested": "tournoi contesté : date, nombre de joueurs ou structure en désaccord entre sources",
    "tournament_rejected": "tournoi rejeté (import erroné) : jamais compté, quelle que soit la politique",
}
FLAGS = {"draw_played": "nul joué : compté, publié à part, jamais dans un taux de victoire",
         "tournament_flagged": "tournoi signalé : pays, organisateur ou identifiant externe contesté (sans exclusion)",
         "tournament_contested": "tournoi contesté, gardé par la politique (exclude_contested = False)"}
# champs du tournoi dont la contestation change un calcul (période, dénominateur, structure)
BLOCKING_TOURNAMENT_FIELDS = ("tournament.date", "tournament.players")


def _blocking(field):
    return field in BLOCKING_TOURNAMENT_FIELDS or field.startswith("tournament.structure.")
NOT_PLAYED = {"intentional_draw": "intentional_draw", "draw_unspecified": "draw_unspecified", "penalty": "penalty"}


def _policy(p):
    out = dict(DEFAULT_POLICY)
    out.update(p or {})
    return out


def _tournament_reasons(store, tid, tinfo, p):
    """(motifs d'exclusion, drapeaux) venant du tournoi."""
    t = store.get("tournaments", tid)
    out, flags = [], []
    if t is not None and t.get("status") == "rejected":
        out.append("tournament_rejected")              # définitif : aucune politique ne le réintègre
    elif not t or t.get("status") != "active":
        out.append("tournament_not_active")
    if t is not None:
        if tinfo is None:
            tinfo = {tid: P.period_of(t, P.table(store))}
        _, why = tinfo.get(tid, (None, "no_period"))
        if why:
            out.append(why)
        opened = [d for d in (store.get("disputes", x) for x in t.get("disputes", [])) if d and d["status"] == "open"]
        if any(_blocking(d["field"]) for d in opened):
            (out if p["exclude_contested"] else flags).append("tournament_contested")
        if any(not _blocking(d["field"]) for d in opened):
            flags.append("tournament_flagged")
    return out, flags


def entry_status(store, e, policy=None, tinfo=None):
    p = _policy(policy)
    reasons, flags = [], []
    if e.get("dataset") != store.dataset:
        reasons.append("dataset_mismatch")
    if e.get("status", "active") != "active":
        reasons.append("inactive")
    tr, tf = _tournament_reasons(store, e["tournament_id"], tinfo, p)
    reasons += tr
    flags += tf
    rid = e.get("possible_duplicate_review")
    if rid:
        r = store.get("reviews", rid)
        if r and r["status"] == "pending":
            (reasons if p["exclude_possible_duplicates"] else flags).append("possible_duplicate")
    if e.get("disputes"):
        (reasons if p["exclude_contested"] else flags).append("contested")
    counted = not reasons
    v = e.get("deck_validation")
    deck_reasons = []
    if not e.get("decklist_id") and not (v and v.get("received")):
        deck_reasons.append("no_deck")
    elif v is None:
        deck_reasons.append("deck_not_conform")           # liste antérieure à la validation : jamais présumée conforme
    elif not v.get("complete"):
        deck_reasons.append("deck_incomplete")
    elif not v.get("conform"):
        deck_reasons.append("deck_not_conform")
    return {"id": e["id"], "counted": counted, "reasons": reasons, "flags": flags,
            "deck_usable": counted and not deck_reasons, "deck_reasons": deck_reasons}


def match_status(store, m, policy=None, entry_cache=None, tinfo=None):
    p = _policy(policy)
    reasons, flags = [], []
    if m.get("dataset") != store.dataset:
        reasons.append("dataset_mismatch")
    if m.get("status", "active") != "active":
        reasons.append("inactive")
    tr, tf = _tournament_reasons(store, m["tournament_id"], tinfo, p)
    reasons += tr
    flags += tf
    if m.get("outcome") != "played":
        reasons.append(NOT_PLAYED.get(m.get("outcome"), "not_played"))
    elif m.get("winner") == "draw":
        flags.append("draw_played")
    if m.get("disputes"):
        (reasons if p["exclude_contested"] else flags).append("contested")
    for k in ("entry_a", "entry_b"):
        eid = m.get(k)
        if eid is None:
            continue
        es = (entry_cache or {}).get(eid) or entry_status(store, store.get("entries", eid), policy, tinfo)
        if not es["counted"]:
            reasons.append("entry_excluded")
            break
    return {"id": m["id"], "counted": not reasons, "reasons": reasons, "flags": flags}


def population(store, policy=None, *, dataset):
    """Participations et matchs comptables, avec le motif de chaque exclusion.
    `dataset` est obligatoire et doit être le jeu déclaré par le dossier (sinon DatasetError).
    Une table des périodes invalide lève PeriodTableError : jamais utilisée à moitié."""
    require_dataset(store, dataset)
    tinfo = P.assignments(store)
    entries = {e["id"]: entry_status(store, e, policy, tinfo) for e in store.all("entries")}
    for e in store.all("entries"):
        entries[e["id"]]["period_id"] = tinfo.get(e["tournament_id"], (None, None))[0]
    matches = {m["id"]: match_status(store, m, policy, entries, tinfo) for m in store.all("matches")}
    return {"dataset": dataset, "policy": _policy(policy), "entries": entries, "matches": matches}


def summary(pop):
    def count(d, key="reasons"):
        out = {}
        for s in d.values():
            for r in s[key]:
                out[r] = out.get(r, 0) + 1
        return out
    E, Mt = pop["entries"], pop["matches"]
    return {"entries_total": len(E), "entries_counted": sum(s["counted"] for s in E.values()),
            "entries_excluded_by_reason": count(E),
            "decks_usable": sum(s["deck_usable"] for s in E.values()),
            "decks_excluded_by_reason": count({k: v for k, v in E.items() if v["counted"]}, "deck_reasons"),
            "matches_total": len(Mt), "matches_counted": sum(s["counted"] for s in Mt.values()),
            "matches_excluded_by_reason": count(Mt), "matches_flagged": count(Mt, "flags"),
            "dataset": pop["dataset"], "policy": pop["policy"]}
