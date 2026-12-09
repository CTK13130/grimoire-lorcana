"""Validation manuelle des rapprochements incertains.

decide(store, review_id, "merge" | "distinct", by=..., note=...)
  merge    : le tournoi en attente est fusionné dans le candidat. Ses participations et matchs
             sont rattachés au candidat ; un joueur présent des deux côtés est réuni en une seule
             participation. Le tournoi en attente est conservé avec status = "merged" (historique).
  distinct : le tournoi en attente devient un tournoi à part entière (status = "active").
"""
import datetime


class ReviewError(ValueError):
    pass


def pending(store):
    return [r for r in store.all("reviews") if r["status"] == "pending"]


def decide(store, review_id, decision, *, by, note=None, now=None):
    r = store.get("reviews", review_id)
    if not r:
        raise ReviewError(f"demande inconnue : {review_id}")
    if r["status"] != "pending":
        raise ReviewError(f"demande déjà traitée ({r['decision']})")
    if decision not in ("merge", "distinct"):
        raise ReviewError("décision attendue : merge ou distinct")
    if not by:
        raise ReviewError("l'auteur de la décision est obligatoire")
    now = now or datetime.date.today().isoformat()
    src = store.get("tournaments", r["tournament_id"])
    dst = store.get("tournaments", r["candidate_id"])
    if decision == "distinct":
        src["status"] = "active"
    else:
        if dst.get("status") == "merged":
            raise ReviewError("le candidat a lui-même été fusionné ; traiter d'abord sa fusion")
        by_pid = {e["player_id"]: e for e in store.all("entries") if e["tournament_id"] == dst["id"] and e.get("player_id")}
        remap = {}
        for e in [e for e in store.all("entries") if e["tournament_id"] == src["id"]]:
            twin = by_pid.get(e.get("player_id")) if e.get("player_id") else None
            if twin:
                for k in ("rank", "record", "decklist_id"):
                    if twin.get(k) is None and e.get(k) is not None:
                        twin[k] = e[k]
                twin["sources"].extend(e["sources"])
                remap[e["id"]] = twin["id"]
                del store.t["entries"][e["id"]]
            else:
                e["tournament_id"] = dst["id"]
        for m in store.all("matches"):
            if m["tournament_id"] == src["id"]:
                m["tournament_id"] = dst["id"]
                m["entry_a"] = remap.get(m["entry_a"], m["entry_a"])
                if m.get("entry_b"):
                    m["entry_b"] = remap.get(m["entry_b"], m["entry_b"])
        for u in store.all("unresolved"):
            if u["tournament_id"] == src["id"]:
                u["tournament_id"] = dst["id"]
                u["entry_id"] = remap.get(u["entry_id"], u["entry_id"])
        dst["sources"].extend(src["sources"])
        dst["external_ids"].update(src.get("external_ids") or {})
        for k in ("country", "organizer", "players"):
            if dst.get(k) is None and src.get(k) is not None:
                dst[k] = src[k]
        src["status"] = "merged"
        src["merged_into"] = dst["id"]
        store.put("merges", {"id": "g_" + review_id[2:], "import_run": None, "target": dst["id"], "merged": src["id"],
                             "level": r["level"], "score": r["score"], "reasons": r["reasons"],
                             "to_confirm": False, "at": now, "by": by})
    r.update(status="decided", decision=decision, decided_at=now, decided_by=by, note=note)
    return r
