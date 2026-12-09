"""Population analysable : point de connexion entre les données brutes et le futur moteur
statistique (corrections C5, C6 et S5). Ce module ne calcule AUCUNE statistique : il dit
seulement quels enregistrements peuvent être comptés, et pourquoi les autres sont écartés.

Règles par défaut (DEFAULT_POLICY) :
  participation comptée si :
    - elle est active (pas absorbée par une fusion) et son tournoi est actif (ni fusionné, ni en
      attente de validation) ;
    - elle n'est pas un doublon possible encore en attente de décision (S5) ;
    - elle n'est pas contestée (C5) — sinon exclue par défaut, ou gardée avec le drapeau
      « contested » si la politique le demande.
  liste utilisable pour les analyses de decks / performances par deck si la participation est
  comptée ET sa liste est conforme (C6). Une liste reçue mais non conforme n'est jamais
  utilisée comme deck valide.
  match compté si : actif, tournoi actif, résultat joué (`played` : ni abandon, ni forfait,
  ni exemption, ni inconnu), non contesté, et ses deux participations sont comptées.

Chaque exclusion est motivée ; summary() donne les effectifs par motif.
"""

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
    "entry_excluded": "une des participations est écartée",
}


def _policy(p):
    out = dict(DEFAULT_POLICY)
    out.update(p or {})
    return out


def entry_status(store, e, policy=None):
    p = _policy(policy)
    reasons, flags = [], []
    if e.get("status", "active") != "active":
        reasons.append("inactive")
    t = store.get("tournaments", e["tournament_id"])
    if not t or t.get("status") != "active":
        reasons.append("tournament_not_active")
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


def match_status(store, m, policy=None, entry_cache=None):
    p = _policy(policy)
    reasons, flags = [], []
    if m.get("status", "active") != "active":
        reasons.append("inactive")
    t = store.get("tournaments", m["tournament_id"])
    if not t or t.get("status") != "active":
        reasons.append("tournament_not_active")
    if m.get("outcome") != "played":
        reasons.append("not_played")
    if m.get("disputes"):
        (reasons if p["exclude_contested"] else flags).append("contested")
    for k in ("entry_a", "entry_b"):
        eid = m.get(k)
        if eid is None:
            continue
        es = (entry_cache or {}).get(eid) or entry_status(store, store.get("entries", eid), policy)
        if not es["counted"]:
            reasons.append("entry_excluded")
            break
    return {"id": m["id"], "counted": not reasons, "reasons": reasons, "flags": flags}


def population(store, policy=None):
    """Participations et matchs comptables, avec le motif de chaque exclusion."""
    entries = {e["id"]: entry_status(store, e, policy) for e in store.all("entries")}
    matches = {m["id"]: match_status(store, m, policy, entries) for m in store.all("matches")}
    return {"policy": _policy(policy), "entries": entries, "matches": matches}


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
            "matches_excluded_by_reason": count(Mt), "policy": pop["policy"]}
