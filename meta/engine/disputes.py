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
  Une valeur saisie à la main (« value ») est validée selon le champ, avec les règles de l'import,
  et exige une note (justification, source consultée). « keep » et « incoming » reprennent une
  valeur déjà fournie par une source : note facultative ; auteur et décision toujours tracés.
  La résolution est refusée, et entièrement annulée, si elle introduit une erreur d'intégrité.
  Un nul précisé par une décision manuelle est tracé sur le match (`manual_result`).
- Une contestation n'est jamais supprimée. Si la fusion qui l'a créée est annulée, ou si le
  tournoi qu'elle vise est rejeté, elle passe à `cancelled` (avec l'événement, le motif et
  l'auteur dans son historique).
- Aucune contestation ne peut être résolue sur une donnée d'un tournoi rejeté (statut définitif :
  une résolution ne doit jamais modifier ni réactiver ses données).
"""
import copy
import datetime
import hashlib
import json

from . import matches as M
from .integrity import check as integrity_check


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


def _pos_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def _games(value, winner, outcome, best_of):
    if value is None:
        return None
    if isinstance(value, dict):
        if set(value) - {"a", "b", "draws"} or not {"a", "b"} <= set(value):
            raise DisputeError(f"manches invalides : {value!r} (attendu : {{a, b, draws}})")
        value = [value["a"], value["b"], value.get("draws", 0)]
    try:
        return M.validate_games(value, winner, outcome, best_of=best_of)
    except M.MatchError as e:
        raise DisputeError(str(e))


def _best_of(store, rec):
    t = store.get("tournaments", rec.get("tournament_id")) or {}
    st = t.get("structure") or {}
    return st.get("best_of_top", st.get("best_of")) if rec.get("phase") == "top" else st.get("best_of")


def validate_value(store, d, rec, value):
    """Contrôle d'une valeur saisie à la main, selon le champ contesté. Retourne la valeur
    normalisée ou lève DisputeError. Rien n'est deviné ni complété."""
    f = d["field"]
    if f == "match.result":
        if not isinstance(value, dict) or set(value) - {"outcome", "winner", "games"} or \
                not {"outcome", "winner"} <= set(value):
            raise DisputeError("résultat attendu : {outcome, winner, games}")
        out, win = value["outcome"], value["winner"]
        if out not in M.OUTCOMES:
            raise DisputeError(f"issue inconnue : {out!r}")
        allowed = {"unknown": {None}, "bye": {"a"}, "intentional_draw": {"draw"}, "draw_unspecified": {"draw"},
                   "played": {"a", "b", "draw"}, "concession": {"a", "b"}, "forfeit": {"a", "b"},
                   "penalty": {"a", "b"}}[out]
        if win not in allowed:
            raise DisputeError(f"vainqueur {win!r} incohérent avec l'issue {out}")
        if (out == "bye") != (rec.get("entry_b") is None):
            raise DisputeError("une exemption n'a pas d'adversaire, et un match avec adversaire n'est pas une exemption")
        return {"outcome": out, "winner": win, "games": _games(value.get("games"), win, out, _best_of(store, rec))}
    if f == "match.games":
        return _games(value, rec.get("winner"), rec.get("outcome"), _best_of(store, rec))
    if f == "entry.rank":
        if not _pos_int(value):
            raise DisputeError(f"rang invalide : {value!r} (entier positif)")
        return value
    if f == "entry.record":
        if not (isinstance(value, dict) and set(value) == {"w", "l", "d"} and
                all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in value.values())):
            raise DisputeError(f"bilan invalide : {value!r} (attendu : {{w, l, d}} entiers ≥ 0)")
        return value
    if f == "entry.decklist_id":
        return value                                  # contrôlé par _apply (liste d'origine exigée)
    if f == "tournament.players":
        if not _pos_int(value):
            raise DisputeError(f"nombre de joueurs invalide : {value!r}")
        return value
    if f == "tournament.date":
        try:
            ok = isinstance(value, str) and datetime.date.fromisoformat(value).isoformat() == value
        except ValueError:
            ok = False
        if not ok:
            raise DisputeError(f"date invalide : {value!r} (AAAA-MM-JJ)")
        return value
    if f in ("tournament.country", "tournament.organizer") or f.startswith("tournament.external_ids."):
        if not (isinstance(value, str) and value.strip()):
            raise DisputeError(f"valeur invalide pour {f} : {value!r} (texte non vide)")
        return value
    if f == "tournament.structure.rounds":
        if not _pos_int(value):
            raise DisputeError(f"nombre de rondes invalide : {value!r}")
        return value
    if f == "tournament.structure.top_cut":
        if not (isinstance(value, int) and not isinstance(value, bool) and value >= 0):
            raise DisputeError(f"taille de Top Cut invalide : {value!r} (entier ≥ 0)")
        return value
    if f == "tournament.structure.best_of_top":
        if value not in M.BEST_OF or isinstance(value, bool):
            raise DisputeError(f"best_of_top invalide : {value!r} (1 ou 3)")
        return value
    raise DisputeError(f"saisie manuelle non prise en charge pour {f}")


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
    if f.startswith("tournament.structure."):
        k = f.split(".", 2)[2]
        st = rec.setdefault("structure", {})
        prev = copy.deepcopy(st.get(k))
        st[k] = copy.deepcopy(value)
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
    if decision == "value" and not (isinstance(note, str) and note.strip()):
        raise DisputeError("une valeur saisie à la main exige une note (justification, source consultée)")
    for t in d["records"]:
        rec = store.get(t["table"], t["id"]) or {}
        tid = t["id"] if t["table"] == "tournaments" else rec.get("tournament_id")
        if (store.get("tournaments", tid) or {}).get("status") == "rejected":
            raise DisputeError(f"contestation sur une donnée du tournoi rejeté {tid} : résolution impossible")
    now = now or datetime.date.today().isoformat()
    with store.transaction():
        before = set(integrity_check(store))
        event = {"event": "dispute_resolved", "dispute": did, "decision": decision, "by": by, "at": now}
        applied = previous = None
        for t in d["records"]:
            rec = store.get(t["table"], t["id"])
            if rec is None:
                raise DisputeError(f"donnée visée introuvable : {t['id']}")
            if decision != "keep":
                applied = d["incoming"] if decision == "incoming" else validate_value(store, d, rec, value)
                previous = _apply(store, d, rec, applied)
                if decision == "value" and d["field"] == "match.result" and applied["winner"] == "draw":
                    rec["manual_result"] = {"dispute": did, "outcome": applied["outcome"], "by": by, "at": now,
                                            "note": note}
            rec["disputes"] = [x for x in rec.get("disputes", []) if x != did]
            rec.setdefault("history", []).append(event)
        d.update(status="resolved", resolution={"decision": decision, "applied": copy.deepcopy(applied),
                                                "previous": previous, "by": by, "at": now, "note": note})
        d["history"].append({"event": "resolved", "decision": decision, "by": by, "at": now, "note": note})
        new = sorted(set(integrity_check(store)) - before)
        if new:
            raise DisputeError("résolution refusée, elle introduirait des erreurs d'intégrité : " + " ; ".join(new))
        return d


def cancel(store, did, *, reason, now=None, by=None):
    """Annulation d'une contestation (jamais supprimée) : annulation de la fusion qui l'a créée,
    ou rejet du tournoi qu'elle vise."""
    d = store.get("disputes", did)
    if not d:
        return None
    now = now or datetime.date.today().isoformat()
    d["status"] = "cancelled"
    ev = {"event": "cancelled", "at": now, "reason": reason}
    if by:
        ev["by"] = by
    d["history"].append(ev)
    return d
