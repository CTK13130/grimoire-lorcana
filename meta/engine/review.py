"""Validation manuelle des rapprochements incertains ou ambigus.

decide(store, review_id, "merge" | "distinct", by=..., target=..., note=...)

  merge    : le tournoi en attente est fusionné dans le tournoi `target` (obligatoire si la
             demande a plusieurs candidats ; sinon le candidat unique).
             - Participations : une participation dont le joueur (pseudonyme) existe déjà dans le
               tournoi cible est réunie avec celle-ci. Les champs vides sont complétés, les
               valeurs différentes sont journalisées comme conflits (la valeur existante est gardée).
               La participation absorbée reste dans meta/db avec status = "merged" et merged_into.
               Les autres participations sont rattachées au tournoi cible (historique dans `history`).
             - Matchs : les références sont remappées, les deux participations sont remises dans
               l'ordre canonique. Un match devenu identique à un match existant (même phase, même
               ronde, mêmes participations) est réuni avec lui : sources conservées, résultat
               inconnu complété, résultat contradictoire journalisé (le résultat existant est gardé).
               Le match absorbé reste avec status = "merged".
             - Cartes non reconnues : rattachées au tournoi et à la participation cibles.
             - Le tournoi en attente reste avec status = "merged" et merged_into.
             - Une entrée est ajoutée au journal `merges`, avec tous les conflits.
  distinct : le tournoi en attente devient un tournoi à part entière (status = "active").

L'opération est transactionnelle : en cas d'erreur, le Store est restauré à l'identique.
"""
import datetime

from .importer import active, canonical_pair, find_match, merge_match_into


class ReviewError(ValueError):
    pass


def pending(store):
    return [r for r in store.all("reviews") if r["status"] == "pending"]


def decide(store, review_id, decision, *, by, target=None, note=None, now=None):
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
    with store.transaction():
        conflicts = []
        if decision == "distinct":
            if target:
                raise ReviewError("« distinct » ne prend pas de tournoi cible")
            store.get("tournaments", r["tournament_id"])["status"] = "active"
        else:
            ids = [c["id"] for c in r["candidates"]]
            if target is None:
                if len(ids) > 1:
                    raise ReviewError("plusieurs candidats : préciser le tournoi cible (" + ", ".join(ids) + ")")
                target = ids[0]
            if target not in ids:
                raise ReviewError(f"{target} ne fait pas partie des candidats de cette demande")
            conflicts = _merge(store, r, target, by, now)
        r.update(status="decided", decision=decision, target=target, decided_at=now, decided_by=by, note=note)
        r["conflicts"] = conflicts
        return r


def _merge(store, r, target, by, now):
    src = store.get("tournaments", r["tournament_id"])
    dst = store.get("tournaments", target)
    if dst is None or dst.get("status") != "active":
        raise ReviewError(f"le tournoi cible {target} n'est pas actif (fusionné ou en attente)")
    conflicts = []
    mark = {"event": "merged_tournament", "from": src["id"], "to": dst["id"], "review": r["id"], "at": now}

    # ---- participations ------------------------------------------------------------
    twins = {e["player_id"]: e for e in active(store.all("entries")) if e["tournament_id"] == dst["id"] and e.get("player_id")}
    remap = {}
    for e in [e for e in active(store.all("entries")) if e["tournament_id"] == src["id"]]:
        twin = twins.get(e.get("player_id")) if e.get("player_id") else None
        if twin:
            for k in ("rank", "record", "decklist_id", "deck_complete"):
                if twin.get(k) is None and e.get(k) is not None:
                    twin[k] = e[k]
                elif e.get(k) is not None and twin.get(k) != e[k]:
                    conflicts.append({"field": f"entry.{k}", "entry": twin["id"], "absorbed": e["id"],
                                      "kept": twin.get(k), "incoming": e[k]})
            twin["sources"].extend(s for s in e["sources"] if s not in twin["sources"])
            twin.setdefault("history", []).append(dict(mark, event="absorbed_entry", entry=e["id"]))
            e["status"], e["merged_into"] = "merged", twin["id"]
            e.setdefault("history", []).append(dict(mark, event="absorbed_into", entry=twin["id"]))
            remap[e["id"]] = twin["id"]
        else:
            e["tournament_id"] = dst["id"]
            e.setdefault("history", []).append(mark)

    # ---- matchs -----------------------------------------------------------------------
    for m in [m for m in active(store.all("matches")) if m["tournament_id"] == src["id"]]:
        a = remap.get(m["entry_a"], m["entry_a"])
        b = remap.get(m["entry_b"], m["entry_b"]) if m.get("entry_b") else None
        if a == b:
            raise ReviewError(f"fusion impossible : le match {m['id']} opposerait un joueur à lui-même")
        a, b, winner, games = canonical_pair(a, b, m["winner"], m.get("games"))
        dup = find_match(store, dst["id"], m.get("phase"), m.get("round"), a, b, exclude=m["id"])
        if dup:
            merge_match_into(dup, m["outcome"], winner, games, m["sources"], conflicts, f"fusion {r['id']}")
            dup.setdefault("history", []).append(dict(mark, event="absorbed_match", match=m["id"]))
            m["status"], m["merged_into"] = "merged", dup["id"]
            m.setdefault("history", []).append(dict(mark, event="absorbed_into", match=dup["id"]))
        else:
            m.update(tournament_id=dst["id"], entry_a=a, entry_b=b, winner=winner, games=games)
            m.setdefault("history", []).append(mark)

    # ---- cartes non reconnues ------------------------------------------------------------
    for u in store.all("unresolved"):
        if u["tournament_id"] == src["id"]:
            u["tournament_id"] = dst["id"]
            u["entry_id"] = remap.get(u["entry_id"], u["entry_id"])

    # ---- tournoi ----------------------------------------------------------------------
    for k in ("country", "organizer", "players"):
        if dst.get(k) is None and src.get(k) is not None:
            dst[k] = src[k]
        elif src.get(k) is not None and dst.get(k) != src[k]:
            conflicts.append({"field": f"tournament.{k}", "kept": dst.get(k), "incoming": src[k]})
    dst["sources"].extend(s for s in src["sources"] if s not in dst["sources"])
    for k, v in (src.get("external_ids") or {}).items():
        if k in dst["external_ids"] and dst["external_ids"][k] != v:
            conflicts.append({"field": f"tournament.external_ids.{k}", "kept": dst["external_ids"][k], "incoming": v})
        else:
            dst["external_ids"][k] = v
    src["status"], src["merged_into"] = "merged", dst["id"]
    cand = next(c for c in r["candidates"] if c["id"] == dst["id"])
    store.put("merges", {"id": "g_" + r["id"][2:], "import_run": None, "review": r["id"], "target": dst["id"],
                         "merged": src["id"], "level": r["level"], "score": cand["score"],
                         "reasons": cand["reasons"], "to_confirm": False, "conflicts": conflicts,
                         "at": now, "by": by})
    return conflicts
