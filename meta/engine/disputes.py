"""Données contestées (correction C5).

Un conflit (deux sources donnent des valeurs différentes pour la même donnée) n'est plus
seulement écrit dans un journal : il devient un enregistrement `disputes` et les données
concernées portent son identifiant dans leur champ `disputes` (liste des contestations OUVERTES).

  disputes.jsonl : id, field, records[] {table, id}, kept, incoming, detail (le conflit brut),
                   origin {import_run | merge | review}, status (open | resolved | cancelled),
                   created_at, resolution {decision, applied, previous, by, at, note}, history[]

- Une donnée est « contestée » tant qu'au moins une contestation ouverte la vise
  (`is_contested`). Les analyses l'excluent ou la signalent (population.py).
- La valeur conservée pendant la contestation reste la valeur existante ; la valeur entrante
  n'est jamais perdue : elle est dans la contestation.
- resolve() tranche sans perte : décision (keep | incoming | value), valeur appliquée, valeur
  précédente, auteur, date, note ; la contestation passe à `resolved` et reste en base.
- Une contestation n'est jamais supprimée. Si la fusion qui l'a créée est annulée, elle passe à
  `cancelled` (avec l'événement dans son historique).
"""
import copy
import datetime
import hashlib
import json


class DisputeError(ValueError):
    pass


def _target(conflict):
    f = conflict["field"]
    if f.startswith("entry."):
        return [("entries", conflict["entry"])]
    if f.startswith("match."):
        return [("matches", conflict["match"])]
    if f.startswith("tournament."):
        return [("tournaments", conflict["tournament"])]
    raise DisputeError(f"conflit sans cible connue : {f}")


def dispute_id(conflict, origin):
    raw = json.dumps({"c": {k: v for k, v in conflict.items() if k != "dispute_id"}, "o": origin},
                     sort_keys=True, ensure_ascii=False)
    return "x_" + hashlib.sha1(raw.encode()).hexdigest()[:14]


def open_disputes(store, conflicts, *, origin, now=None, log=None):
    """Transforme des conflits en contestations ouvertes et marque les données visées.
    `log` (MergeLog) mémorise l'état des données avant marquage, pour l'annulation de fusion."""
    now = now or datetime.date.today().isoformat()
    created = []
    for c in conflicts:
        did = dispute_id(c, origin)
        c["dispute_id"] = did
        if store.get("disputes", did):
            continue
        targets = _target(c)
        for table, rid in targets:
            rec = store.get(table, rid)
            if rec is None:
                raise DisputeError(f"conflit sur un enregistrement inconnu : {rid}")
            if log is not None:
                log.touch(table, rec)
            ds = rec.setdefault("disputes", [])
            if did not in ds:
                ds.append(did)
        store.put("disputes", {"id": did, "field": c["field"], "records": [{"table": t, "id": i} for t, i in targets],
                               "kept": copy.deepcopy(c.get("kept")), "incoming": copy.deepcopy(c.get("incoming")),
                               "detail": copy.deepcopy(c), "origin": origin, "status": "open", "created_at": now,
                               "resolution": None, "history": [{"event": "opened", "at": now, "origin": origin}]})
        created.append(did)
    return created


def is_contested(rec):
    return bool(rec.get("disputes"))


def open_for(store, rec):
    return [store.get("disputes", d) for d in rec.get("disputes", [])]


def _apply(store, d, rec, value):
    """Applique une valeur à la donnée visée. Retourne la valeur précédente."""
    f = d["field"]
    if f.startswith("entry."):
        k = f.split(".", 1)[1]
        if k == "decklist_id":
            src = store.get("entries", d["detail"].get("absorbed") or "")
            if value is not None and value != rec.get("decklist_id"):
                if not src or src.get("decklist_id") != value:
                    raise DisputeError("changer de decklist exige la participation d'origine de cette liste "
                                       "(absente) : réimporter la bonne liste ou garder l'existante")
                prev = {x: copy.deepcopy(rec.get(x)) for x in ("decklist_id", "deck_validation", "deck_complete")}
                for x in ("decklist_id", "deck_validation", "deck_complete"):
                    rec[x] = copy.deepcopy(src.get(x))
                return prev
            return {"decklist_id": rec.get("decklist_id")}
        prev = copy.deepcopy(rec.get(k))
        rec[k] = copy.deepcopy(value)
        return prev
    if f == "match.result":
        if not isinstance(value, dict) or not {"outcome", "winner"} <= set(value):
            raise DisputeError("résultat attendu : {outcome, winner, games}")
        prev = {x: copy.deepcopy(rec.get(x)) for x in ("outcome", "winner", "games")}
        rec.update(outcome=value["outcome"], winner=value["winner"], games=copy.deepcopy(value.get("games")))
        return prev
    if f == "match.games":
        prev = copy.deepcopy(rec.get("games"))
        rec["games"] = copy.deepcopy(value)
        return prev
    if f.startswith("tournament.external_ids."):
        k = f.split(".", 2)[2]
        prev = rec["external_ids"].get(k)
        rec["external_ids"][k] = value
        return prev
    if f.startswith("tournament."):
        k = f.split(".", 1)[1]
        prev = copy.deepcopy(rec.get(k))
        rec[k] = copy.deepcopy(value)
        return prev
    raise DisputeError(f"champ non géré : {f}")


def resolve(store, did, decision, *, by, note=None, value=None, now=None):
    """Tranche une contestation : keep (valeur existante), incoming (valeur entrante) ou value."""
    d = store.get("disputes", did)
    if not d:
        raise DisputeError(f"contestation inconnue : {did}")
    if d["status"] != "open":
        raise DisputeError(f"contestation déjà {d['status']}")
    if decision not in ("keep", "incoming", "value"):
        raise DisputeError("décision attendue : keep, incoming ou value")
    if not by:
        raise DisputeError("l'auteur de la décision est obligatoire")
    if decision == "value" and value is None:
        raise DisputeError("la décision « value » exige une valeur")
    now = now or datetime.date.today().isoformat()
    with store.transaction():
        event = {"event": "dispute_resolved", "dispute": did, "decision": decision, "by": by, "at": now}
        applied = previous = None
        for t in d["records"]:
            rec = store.get(t["table"], t["id"])
            if rec is None:
                raise DisputeError(f"donnée visée introuvable : {t['id']}")
            if decision != "keep":
                applied = d["incoming"] if decision == "incoming" else value
                previous = _apply(store, d, rec, applied)
            rec["disputes"] = [x for x in rec.get("disputes", []) if x != did]
            rec.setdefault("history", []).append(event)
        d.update(status="resolved", resolution={"decision": decision, "applied": copy.deepcopy(applied),
                                                "previous": previous, "by": by, "at": now, "note": note})
        d["history"].append({"event": "resolved", "decision": decision, "by": by, "at": now, "note": note})
        return d


def cancel(store, did, *, reason, now=None):
    """Annulation d'une contestation par l'annulation de la fusion qui l'a créée (jamais supprimée)."""
    d = store.get("disputes", did)
    if not d:
        return None
    now = now or datetime.date.today().isoformat()
    d["status"] = "cancelled"
    d["history"].append({"event": "cancelled", "at": now, "reason": reason})
    return d
