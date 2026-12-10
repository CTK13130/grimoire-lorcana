"""Validation manuelle et rejet d'un import erroné.

Deux sortes de demandes (`reviews`, champ kind) :

  kind = "tournament" : rapprochement incertain ou ambigu entre un tournoi importé et des
    tournois existants.
      decide(store, id, "merge", by=..., target=...)  -> merge.merge_tournaments (journalisée,
                                                          annulable avec merge.unmerge, qui rouvre
                                                          alors la demande)
      decide(store, id, "distinct", by=...)           -> le tournoi devient actif, séparé
      decide(store, id, "reject", by=..., note=motif) -> le tournoi est rejeté (import erroné)
    `target` est obligatoire quand la demande a plusieurs candidats.

  kind = "entry" : participation qui ressemble à une participation existante du même tournoi
    (même rang, listes compatibles) sans identité établie (correction C3).
      decide(store, id, "same", by=..., target=...)   -> merge.merge_entries (réunies ; si les
                                                          deux ont un pseudonyme, une équivalence
                                                          d'identité est créée) — annulable
      decide(store, id, "distinct", by=...)           -> rien n'est fusionné

Rejet (statut « rejected », définitif)
--------------------------------------
Un tournoi importé par erreur (mauvais fichier, BO erroné, événement inexistant…) est rejeté,
jamais supprimé : participations, matchs, listes, cartes non reconnues, journaux et historiques
restent en base. Deux points d'entrée :
  - decide(store, review_id, "reject", by=, note=motif) sur une demande de tournoi en attente ;
  - reject_tournament(store, tournament_id, by=, reason=motif) sur un tournoi actif et isolé.
Le motif est obligatoire. Le rejet est refusé, sans aucune modification, si le tournoi :
  - est fusionné ou déjà rejeté (ou en attente, pour le rejet direct : décider sa demande) ;
  - est la cible d'une fusion de tournois appliquée (il contient les données d'autres sources :
    annuler d'abord la fusion) ;
  - contient une fusion de participations appliquée (elle a pu créer une équivalence d'identité
    utilisée ailleurs : l'annuler d'abord) ;
  - est candidat d'une autre demande de validation en attente (la décider d'abord).
Effets : statut « rejected » et bloc `rejection` (auteur, date, motif, demande, imports) ; les
demandes de doublon en attente de ses participations et ses contestations ouvertes sont annulées
(« cancelled »), avec le motif, leur historique conservé. Le tournoi est exclu de toute
population (motif tournament_rejected), n'est plus jamais candidat d'un rapprochement, ne peut
être ni source ni cible d'une fusion, et ses données ne peuvent plus être résolues. Aucune
commande ne le réactive.

Toutes les décisions sont transactionnelles, gardent auteur, date, note et historique, et sont
refusées (entièrement annulées) si elles introduisent une erreur d'intégrité.
"""
import datetime

from .disputes import cancel as cancel_dispute
from .integrity import check as integrity_check
from .merge import merge_entries, merge_tournaments


class ReviewError(ValueError):
    pass


def pending(store, kind=None):
    return [r for r in store.all("reviews") if r["status"] == "pending" and (kind is None or r.get("kind", "tournament") == kind)]


def _guarded(store, op):
    """Exécute op dans une transaction ; refus et annulation complète si une erreur d'intégrité
    nouvelle apparaît (comparaison avant / après, comme les imports et les fusions)."""
    with store.transaction():
        before = set(integrity_check(store))
        out = op()
        new = sorted(set(integrity_check(store)) - before)
        if new:
            raise ReviewError("opération refusée, elle introduirait des erreurs d'intégrité :\n- " + "\n- ".join(new))
        return out


def decide(store, review_id, decision, *, by, target=None, note=None, now=None):
    r = store.get("reviews", review_id)
    if not r:
        raise ReviewError(f"demande inconnue : {review_id}")
    if r["status"] != "pending":
        raise ReviewError(f"demande déjà traitée ({r['status']}, {r.get('decision')})")
    if not by:
        raise ReviewError("l'auteur de la décision est obligatoire")
    kind = r.get("kind", "tournament")
    allowed = ("merge", "distinct", "reject") if kind == "tournament" else ("same", "distinct")
    if decision not in allowed:
        raise ReviewError("décision attendue : " + " ou ".join(allowed))
    now = now or datetime.date.today().isoformat()

    def op():
        r = store.get("reviews", review_id)
        if decision == "reject":
            if target:
                raise ReviewError("« reject » ne prend pas de cible")
            t = store.get("tournaments", r["tournament_id"])
            if not t or t.get("status") != "pending_review":
                raise ReviewError(f"le tournoi {r['tournament_id']} n'est pas en attente de validation")
            _reject(store, t, by=by, reason=note, now=now, review=r)
            return r
        if decision == "distinct":
            if target:
                raise ReviewError("« distinct » ne prend pas de cible")
            if kind == "tournament":
                store.get("tournaments", r["tournament_id"])["status"] = "active"
            r.update(status="decided", decision=decision, target=None, decided_at=now, decided_by=by, note=note,
                     conflicts=[], merge_id=None)
        else:
            ids = [c["id"] for c in r["candidates"]]
            tgt = target
            if tgt is None:
                if len(ids) > 1:
                    raise ReviewError("plusieurs candidats : préciser la cible (" + ", ".join(ids) + ")")
                tgt = ids[0]
            if tgt not in ids:
                raise ReviewError(f"{tgt} ne fait pas partie des candidats de cette demande")
            # la demande est marquée décidée avant la fusion : la fusion est contrôlée sur un état
            # où le tournoi absorbé n'attend plus de décision (contrôle d'intégrité cohérent)
            r.update(status="decided", decision=decision, target=tgt, decided_at=now, decided_by=by, note=note,
                     conflicts=[], merge_id=None)
            if kind == "tournament":
                ct = store.get("tournaments", tgt)
                if ct and ct.get("status") == "rejected":
                    raise ReviewError(f"le candidat {tgt} est rejeté : aucune fusion possible")
                cand = next(c for c in r["candidates"] if c["id"] == tgt)
                g = merge_tournaments(store, r["tournament_id"], tgt, level=r["level"], score=cand["score"],
                                      reasons=cand["reasons"], by=by, now=now, review_id=review_id)
            else:
                g = merge_entries(store, r["entry_id"], tgt, by=by, now=now, review_id=review_id)
            r.update(conflicts=g["conflicts"], merge_id=g["id"])
        r.setdefault("history", []).append({"event": "decided", "decision": decision, "by": by, "at": now})
        return r

    return _guarded(store, op)


# ---------------------------------------------------------------------------- rejet ----
def _reason_ok(reason):
    return isinstance(reason, str) and bool(reason.strip())


def reject_problems(store, t, *, review=None):
    """Raisons qui interdisent de rejeter le tournoi t (liste vide : rejet possible)."""
    tid = t["id"]
    st = t.get("status")
    if st == "rejected":
        return [f"le tournoi {tid} est déjà rejeté"]
    if st == "merged":
        return [f"le tournoi {tid} est fusionné dans {t.get('merged_into')} : annuler d'abord la fusion"]
    problems = []
    if review is None and st != "active":
        own = [r["id"] for r in pending(store, "tournament") if r["tournament_id"] == tid]
        problems.append(f"le tournoi {tid} est en attente de validation : décider sa demande "
                        f"({', '.join(own) or '?'}) avec « reject »")
    for g in store.all("merges"):
        if g.get("status", "applied") != "applied":
            continue
        if g.get("kind", "tournament") == "tournament" and g.get("target") == tid:
            problems.append(f"le tournoi {tid} a absorbé {g['merged']} (fusion {g['id']}) : annuler d'abord cette fusion")
        if g.get("kind") == "entry" and g.get("tournament_id") == tid:
            problems.append(f"la fusion de participations {g['id']} est appliquée dans ce tournoi "
                            "(équivalence d'identité possible) : l'annuler d'abord")
    for r in pending(store, "tournament"):
        if r["tournament_id"] != tid and tid in [c["id"] for c in r["candidates"]]:
            problems.append(f"le tournoi {tid} est candidat de la demande en attente {r['id']} : la décider d'abord")
    return problems


def _belongs(store, table, rid, tid):
    rec = store.get(table, rid) or {}
    return rid == tid if table == "tournaments" else rec.get("tournament_id") == tid


def _reject(store, t, *, by, reason, now, review=None):
    if not by:
        raise ReviewError("l'auteur du rejet est obligatoire")
    if not _reason_ok(reason):
        raise ReviewError("le motif du rejet est obligatoire (texte non vide)")
    reason = reason.strip()
    problems = reject_problems(store, t, review=review)
    if problems:
        raise ReviewError("rejet refusé :\n- " + "\n- ".join(problems))
    tid = t["id"]
    why = f"tournoi {tid} rejeté : {reason}"
    event = {"event": "rejected", "tournament": tid, "by": by, "at": now, "reason": reason,
             "review": review["id"] if review else None}
    # demandes de doublon en attente de ses participations : annulées, historique conservé
    cancelled_reviews = []
    for r in pending(store, "entry"):
        if r.get("tournament_id") == tid or _belongs(store, "entries", r["entry_id"], tid):
            r["status"] = "cancelled"
            r.setdefault("history", []).append({"event": "cancelled", "at": now, "by": by, "reason": why})
            cancelled_reviews.append(r["id"])
    # contestations ouvertes sur le tournoi, ses participations ou ses matchs : annulées avec le motif
    cancelled_disputes = []
    for d in store.all("disputes"):
        if d["status"] != "open" or not any(_belongs(store, x["table"], x["id"], tid) for x in d["records"]):
            continue
        cancel_dispute(store, d["id"], reason=why, now=now, by=by)
        for x in d["records"]:
            rec = store.get(x["table"], x["id"])
            if rec is not None:
                rec["disputes"] = [i for i in rec.get("disputes", []) if i != d["id"]]
                rec.setdefault("history", []).append({"event": "dispute_cancelled", "dispute": d["id"],
                                                      "at": now, "by": by, "reason": why})
        cancelled_disputes.append(d["id"])
    t["status"] = "rejected"
    t["rejection"] = {"by": by, "at": now, "reason": reason, "review": review["id"] if review else None,
                      "import_runs": sorted({s["import_run"] for s in t.get("sources", []) if s.get("import_run")}),
                      "cancelled_reviews": cancelled_reviews, "cancelled_disputes": cancelled_disputes}
    t.setdefault("history", []).append(event)
    if review is not None:
        review.update(status="decided", decision="reject", target=None, decided_at=now, decided_by=by, note=reason,
                      conflicts=[], merge_id=None)
        review.setdefault("history", []).append({"event": "decided", "decision": "reject", "by": by, "at": now,
                                                 "reason": reason})
    return t


def reject_tournament(store, tournament_id, *, by, reason, now=None):
    """Rejette un tournoi actif et isolé (import erroné qui n'a rapproché aucun tournoi).
    Motif obligatoire ; refus sans modification si les conditions de sécurité ne sont pas réunies."""
    now = now or datetime.date.today().isoformat()

    def op():
        t = store.get("tournaments", tournament_id)
        if not t:
            raise ReviewError(f"tournoi inconnu : {tournament_id}")
        return _reject(store, t, by=by, reason=reason, now=now)

    return _guarded(store, op)
