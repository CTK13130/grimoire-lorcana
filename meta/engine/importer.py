"""Import normalisé d'un tournoi (format d'entrée « lme-import/1 », décrit dans README.md).

Étapes, dans une seule transaction (rien n'est écrit si une erreur survient) :
 1. validation du fichier ;
 2. contrôle des conditions d'utilisation de la source (refus si non « allowed ») ;
 3. rapprochement avec les tournois existants (certain / probable / incertain) ;
 4. participations : pseudonymisation, lecture des decklists, cartes non reconnues signalées ;
 5. matchs : normalisation des résultats, dédoublonnage ;
 6. journal de l'import.

Un même fichier importé deux fois est détecté (empreinte du contenu) et ignoré.
Aucun nom de joueur n'est écrit dans meta/db/.
"""
import datetime
import hashlib
import json
import os
import re

from . import matches as M
from .cards import inks_of
from .dedup import best_match, deck_fingerprint, functional_fingerprint, norm_title
from .pseudo import get_key, pseudonym
from .sources import require_allowed

SCHEMA = "lme-import/1"
FORMATS = {"core", "infinity", "other"}


class ImportError_(ValueError):
    pass


def _h(*parts, n=16):
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:n]


def _date(s, field):
    try:
        return datetime.date.fromisoformat(s).isoformat()
    except (TypeError, ValueError):
        raise ImportError_(f"{field} : date invalide « {s} » (AAAA-MM-JJ attendu)")


def _record(r):
    if r is None:
        return None
    if isinstance(r, str):
        m = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)(?:\s*-\s*(\d+))?\s*", r)
        if not m:
            raise ImportError_(f"bilan invalide « {r} » (V-D ou V-D-N attendu)")
        r = [int(x) for x in m.groups() if x is not None]
    if not (isinstance(r, list) and len(r) in (2, 3) and all(isinstance(x, int) and x >= 0 for x in r)):
        raise ImportError_(f"bilan invalide {r}")
    return {"w": r[0], "l": r[1], "d": r[2] if len(r) == 3 else 0}


def validate(doc):
    errs = []
    if doc.get("schema") != SCHEMA:
        errs.append(f"schema doit valoir {SCHEMA}")
    for k in ("source_id", "collected_at", "tournament"):
        if not doc.get(k):
            errs.append(f"champ {k} manquant")
    t = doc.get("tournament") or {}
    for k in ("name", "date", "format"):
        if not t.get(k):
            errs.append(f"tournament.{k} manquant")
    if t.get("format") and t["format"] not in FORMATS:
        errs.append(f"tournament.format invalide : {t['format']}")
    if t.get("players") is not None and not (isinstance(t["players"], int) and t["players"] > 0):
        errs.append("tournament.players doit être un entier positif")
    if not isinstance(doc.get("entries", []), list) or not isinstance(doc.get("matches", []), list):
        errs.append("entries et matches doivent être des listes")
    return errs


def run_import(store, index, doc, *, file_name="import.json", anonymous=False, now=None):
    errs = validate(doc)
    if errs:
        raise ImportError_("; ".join(errs))
    src = require_allowed(store, doc["source_id"])
    if src["kind"] != "manual" and not doc.get("source_ref"):
        raise ImportError_("source_ref (adresse de la page d'origine) obligatoire pour cette source")
    collected = _date(doc["collected_at"], "collected_at")
    tdoc = doc["tournament"]
    tdate = _date(tdoc["date"], "tournament.date")
    warnings = []
    if collected < tdate:
        warnings.append("date de collecte antérieure à la date du tournoi")

    canon = json.dumps(doc, ensure_ascii=False, sort_keys=True)
    run_id = "r_" + _h(canon, n=12)
    if store.get("import_runs", run_id):
        return {"run_id": run_id, "status": "already_imported", "warnings": [], "counts": {}}

    key = None if anonymous else get_key()
    now = now or datetime.date.today().isoformat()
    prov = {"source_id": src["id"], "source_ref": doc.get("source_ref"), "collected_at": collected, "import_run": run_id}
    counts = {k: 0 for k in ("tournaments_new", "tournaments_merged", "entries_new", "entries_merged",
                             "decklists_new", "matches_new", "matches_duplicate", "unresolved")}
    conflicts = []

    # ---- 3. tournoi ------------------------------------------------------------------
    ext = {src["id"]: str(doc["source_event_id"])} if doc.get("source_event_id") else {}
    new_t = {
        "name": tdoc["name"].strip(), "name_norm": norm_title(tdoc["name"]), "date": tdate,
        "format": tdoc["format"], "country": tdoc.get("country"), "organizer": tdoc.get("organizer"),
        "players": tdoc.get("players"), "structure": tdoc.get("structure") or {},
        "external_ids": ext, "period_id": None,
    }
    found = best_match(new_t, store.all("tournaments"))
    review = None
    if found and found[0] in ("certain", "probable"):
        level, score, why, target = found
        t = target
        for k in ("country", "organizer", "players"):
            if t.get(k) is None and new_t.get(k) is not None:
                t[k] = new_t[k]
            elif new_t.get(k) is not None and t.get(k) != new_t[k]:
                conflicts.append({"field": f"tournament.{k}", "kept": t.get(k), "incoming": new_t[k]})
        for k, v in (new_t["structure"] or {}).items():
            t["structure"].setdefault(k, v)
        t["external_ids"].update(ext)
        t["sources"].append(prov)
        store.put("merges", {"id": "g_" + _h(run_id, t["id"]), "import_run": run_id, "target": t["id"],
                             "level": level, "score": score, "reasons": why,
                             "to_confirm": level == "probable", "at": now})
        counts["tournaments_merged"] += 1
    else:
        tid = "t_" + _h(src["id"], doc.get("source_event_id") or "", new_t["name_norm"], tdate, tdoc["format"], n=12)
        if store.get("tournaments", tid):
            tid = "t_" + _h(tid, run_id, n=12)
        t = dict(new_t, id=tid, status="active", sources=[prov])
        if found:  # incertain : pas de fusion, validation manuelle obligatoire
            level, score, why, cand = found
            t["status"] = "pending_review"
            review = {"id": "v_" + _h(tid, cand["id"], n=12), "tournament_id": tid, "candidate_id": cand["id"],
                      "level": level, "score": score, "reasons": why, "status": "pending",
                      "created_at": now, "decided_at": None, "decision": None, "decided_by": None, "note": None}
            store.put("reviews", review)
        store.put("tournaments", t)
        counts["tournaments_new"] += 1

    # ---- 4. participations -------------------------------------------------------------
    by_player = {}       # nom dans le fichier -> entry_id (en mémoire seulement)
    existing = {e["player_id"]: e for e in store.all("entries") if e["tournament_id"] == t["id"] and e.get("player_id")}

    def entry_for(i, ed):
        pid = pseudonym(ed.get("player"), key) if (key and ed.get("player")) else None
        rec = _record(ed.get("record"))
        rank = ed.get("rank")
        if rank is not None and not (isinstance(rank, int) and rank > 0):
            raise ImportError_(f"entrée {i} : rang invalide {rank}")
        deck_id, unresolved, complete, deck_info = None, [], None, None
        if ed.get("deck"):
            if isinstance(ed["deck"], str):
                cards, unresolved, ignored = index.parse_deck(ed["deck"])
                if ignored:
                    warnings.append(f"entrée {i} : {len(ignored)} ligne(s) ignorée(s) (titres, texte)")
            else:
                cards = []
                for c in ed["deck"]:
                    cid, origin, why = index.resolve(c.get("name"), c.get("card_id"))
                    if cid:
                        cards.append({"card_id": cid, "qty": int(c["qty"]), "id_origin": origin})
                    else:
                        unresolved.append({"line": f"{c.get('qty')} {c.get('name') or c.get('card_id')}", "qty": c.get("qty"), "reason": why})
            if cards:
                fp = deck_fingerprint(cards)
                deck_id = "d_" + fp[:16]
                total = sum(c["qty"] for c in cards)
                inks = sorted({ink for c in cards for ink in inks_of(index.by_id[c["card_id"]])})
                if not store.get("decklists", deck_id):
                    store.put("decklists", {"id": deck_id, "fingerprint": fp,
                                            "functional_fingerprint": functional_fingerprint(cards, index),
                                            "cards": cards, "total": total, "inks": inks, "first_import_run": run_id})
                    counts["decklists_new"] += 1
                complete = not unresolved and total >= 60
                deck_info = (total, inks)
            else:
                complete = False
        e = None
        if pid and pid in existing:
            e = existing[pid]
            for k, v in (("rank", rank), ("record", rec), ("decklist_id", deck_id)):
                if e.get(k) is None and v is not None:
                    e[k] = v
                elif v is not None and e.get(k) != v:
                    conflicts.append({"field": f"entry.{k}", "entry": e["id"], "kept": e.get(k), "incoming": v})
            e["sources"].append(prov)
            counts["entries_merged"] += 1
        elif not pid and deck_id:
            for o in store.all("entries"):
                if o["tournament_id"] == t["id"] and not o.get("player_id") and o.get("rank") == rank and o.get("decklist_id") == deck_id:
                    e = o
                    o["sources"].append(prov)
                    counts["entries_merged"] += 1
                    break
        if e is None:
            e = {"id": "e_" + _h(run_id, i), "tournament_id": t["id"], "player_id": pid, "rank": rank,
                 "record": rec, "decklist_id": deck_id, "deck_complete": complete,
                 "archetype_id": None, "sources": [prov]}
            store.put("entries", e)
            counts["entries_new"] += 1
            if pid:
                existing[pid] = e
        for u in unresolved:
            store.put("unresolved", {"id": "u_" + _h(run_id, e["id"], u["line"]), "line": u["line"], "qty": u["qty"],
                                     "reason": u["reason"], "tournament_id": t["id"], "entry_id": e["id"],
                                     "source_id": src["id"], "import_run": run_id, "status": "open"})
            counts["unresolved"] += 1
        if ed.get("player"):
            by_player[ed["player"]] = e["id"]
        return e

    for i, ed in enumerate(doc.get("entries", [])):
        entry_for(i, ed)

    if t.get("players") and len([e for e in store.all("entries") if e["tournament_id"] == t["id"]]) > t["players"]:
        warnings.append("plus de participations que de joueurs annoncés")

    # ---- 5. matchs ------------------------------------------------------------------------
    def eid(name, i):
        if name in by_player:
            return by_player[name]
        if not name:
            return None
        return entry_for(f"m{i}", {"player": name}).get("id")

    for i, md in enumerate(doc.get("matches", [])):
        a, b = md.get("a"), md.get("b")
        if not a:
            raise ImportError_(f"match {i} : joueur A manquant")
        if anonymous:
            raise ImportError_("les matchs ont besoin des joueurs : import anonyme impossible")
        outcome, winner = M.normalize(md.get("result"), md.get("reason"), has_b=bool(b))
        games = M.validate_games(md.get("games"), winner, outcome)
        ea, eb = eid(a, i), eid(b, i)
        if eb is not None and eb < ea:  # ordre canonique : identifiants triés
            ea, eb = eb, ea
            winner = {"a": "b", "b": "a"}.get(winner, winner)
            if games:
                games = {"a": games["b"], "b": games["a"], "draws": games["draws"]}
        rnd = md.get("round")
        dup = next((m for m in store.all("matches") if m["tournament_id"] == t["id"] and m.get("round") == rnd
                    and m["entry_a"] == ea and m["entry_b"] == eb), None)
        if dup:
            counts["matches_duplicate"] += 1
            if (dup["outcome"], dup["winner"]) != (outcome, winner):
                if dup["outcome"] == "unknown":
                    dup.update(outcome=outcome, winner=winner, games=games)
                else:
                    conflicts.append({"field": "match.result", "match": dup["id"], "kept": [dup["outcome"], dup["winner"]], "incoming": [outcome, winner]})
            dup["sources"].append(prov)
            continue
        store.put("matches", {"id": "m_" + _h(run_id, i), "tournament_id": t["id"], "round": rnd,
                              "phase": md.get("phase") or "swiss", "entry_a": ea, "entry_b": eb,
                              "outcome": outcome, "winner": winner, "games": games, "sources": [prov]})
        counts["matches_new"] += 1

    store.put("import_runs", {"id": run_id, "file": os.path.basename(file_name), "source_id": src["id"],
                              "at": now, "tournament_id": t["id"], "counts": counts,
                              "conflicts": conflicts, "warnings": warnings,
                              "review_id": review["id"] if review else None})
    return {"run_id": run_id, "status": "imported", "tournament_id": t["id"], "tournament_status": t["status"],
            "review": review, "counts": counts, "conflicts": conflicts, "warnings": warnings}
