"""Validation manuelle.

Deux sortes de demandes (`reviews`, champ kind) :

  kind = "tournament" : rapprochement incertain ou ambigu entre un tournoi importé et des
    tournois existants.
      decide(store, id, "merge", by=..., target=...)  -> merge.merge_tournaments (journalisée,
                                                          annulable avec merge.unmerge)
      decide(store, id, "distinct", by=...)           -> le tournoi devient actif, séparé
    `target` est obligatoire quand la demande a plusieurs candidats.

  kind = "entry" : participation qui ressemble à une participation existante du même tournoi
    (même rang, listes compatibles) sans identité établie (correction C3).
      decide(store, id, "same", by=..., target=...)   -> merge.merge_entries (réunies ; si les
                                                          deux ont un pseudonyme, une équivalence
                                                          d'identité est créée) — annulable
      decide(store, id, "distinct", by=...)           -> rien n'est fusionné

Toutes les décisions sont transactionnelles et gardent auteur, date, note et historique.
"""
import datetime

from .merge import merge_entries, merge_tournaments


class ReviewError(ValueError):
    pass


def pending(store, kind=None):
    return [r for r in store.all("reviews") if r["status"] == "pending" and (kind is None or r.get("kind", "tournament") == kind)]


def decide(store, review_id, decision, *, by, target=None, note=None, now=None):
    r = store.get("reviews", review_id)
    if not r:
        raise ReviewError(f"demande inconnue : {review_id}")
    if r["status"] != "pending":
        raise ReviewError(f"demande déjà traitée ({r['status']}, {r.get('decision')})")
    if not by:
        raise ReviewError("l'auteur de la décision est obligatoire")
    kind = r.get("kind", "tournament")
    allowed = ("merge", "distinct") if kind == "tournament" else ("same", "distinct")
    if decision not in allowed:
        raise ReviewError("décision attendue : " + " ou ".join(allowed))
    now = now or datetime.date.today().isoformat()
    with store.transaction():
        conflicts, merge_id = [], None
        if decision == "distinct":
            if target:
                raise ReviewError("« distinct » ne prend pas de cible")
            if kind == "tournament":
                store.get("tournaments", r["tournament_id"])["status"] = "active"
        else:
            ids = [c["id"] for c in r["candidates"]]
            if target is None:
                if len(ids) > 1:
                    raise ReviewError("plusieurs candidats : préciser la cible (" + ", ".join(ids) + ")")
                target = ids[0]
            if target not in ids:
                raise ReviewError(f"{target} ne fait pas partie des candidats de cette demande")
            if kind == "tournament":
                cand = next(c for c in r["candidates"] if c["id"] == target)
                g = merge_tournaments(store, r["tournament_id"], target, level=r["level"], score=cand["score"],
                                      reasons=cand["reasons"], by=by, now=now, review_id=review_id)
            else:
                g = merge_entries(store, r["entry_id"], target, by=by, now=now, review_id=review_id)
            conflicts, merge_id = g["conflicts"], g["id"]
        r.update(status="decided", decision=decision, target=target, decided_at=now, decided_by=by, note=note,
                 conflicts=conflicts, merge_id=merge_id)
        r.setdefault("history", []).append({"event": "decided", "decision": decision, "by": by, "at": now})
        return r
