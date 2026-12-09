"""Import normalisé d'un tournoi (format d'entrée « lme-import/1 », décrit dans README.md).

Étapes :
 1. validation du fichier ;
 2. contrôle des conditions d'utilisation de la source (refus si non « allowed ») ;
 3. rapprochement avec les tournois existants (certain / probable / incertain / ambigu) ;
 4. participations : pseudonymisation, lecture des decklists, cartes non reconnues signalées ;
 5. matchs : normalisation des résultats, dédoublonnage (tournoi + phase + ronde + joueurs) ;
 6. journal de l'import.

Transaction : tout le travail se fait dans store.transaction(). Si une erreur survient à
n'importe quelle étape, le Store en mémoire est restauré à l'identique ; rien n'est écrit sur
disque tant que l'appelant n'a pas appelé store.save().

Un même fichier importé deux fois est détecté (empreinte du contenu) et ignoré.
Aucun nom de joueur n'est écrit dans meta/db/.
"""
import datetime
import hashlib
import json
import re

from . import matches as M
from .cards import DeckError, inks_of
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


def positive_int(v):
    """Entier strictement positif (les booléens, flottants et textes sont refusés)."""
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def _qty(v, where):
    if not positive_int(v):
        raise ImportError_(f"{where} : quantité invalide {v!r} (entier strictement positif attendu)")
    return v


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


def active(recs):
    return [r for r in recs if r.get("status", "active") == "active"]


def find_match(store, tournament_id, phase, rnd, ea, eb, exclude=None):
    """Match actif identique : même tournoi, même phase, même ronde, mêmes participations."""
    for m in active(store.all("matches")):
        if (m["id"] != exclude and m["tournament_id"] == tournament_id and m.get("phase") == phase
                and m.get("round") == rnd and m["entry_a"] == ea and m["entry_b"] == eb):
            return m
    return None


def canonical_pair(ea, eb, winner, games):
    """Range les deux participations dans l'ordre des identifiants (inverse winner et manches si besoin)."""
    if eb is not None and eb < ea:
        ea, eb = eb, ea
        winner = {"a": "b", "b": "a"}.get(winner, winner)
        if games:
            games = {"a": games["b"], "b": games["a"], "draws": games["draws"]}
    return ea, eb, winner, games


def merge_match_into(dup, outcome, winner, games, sources, conflicts, origin):
    """Réunit un match entrant avec un match identique existant. Retourne le motif de conflit ou None."""
    dup["sources"].extend(s for s in sources if s not in dup["sources"])
    if (dup["outcome"], dup["winner"]) == (outcome, winner):
        if games is None or dup.get("games") == games:
            return None
        if dup.get("games") is None:
            dup["games"] = games          # score absent complété par un score connu
            return None
        conflicts.append({"field": "match.games", "match": dup["id"], "origin": origin,
                          "kept": dup["games"], "incoming": games})   # score existant conservé
        return "conflict"
    if dup["outcome"] == "unknown":
        dup.update(outcome=outcome, winner=winner, games=games)
        return None
    if outcome == "unknown":
        return None
    conflicts.append({"field": "match.result", "match": dup["id"], "origin": origin,
                      "kept": {"outcome": dup["outcome"], "winner": dup["winner"], "games": dup.get("games")},
                      "incoming": {"outcome": outcome, "winner": winner, "games": games}})
    return "conflict"


def run_import(store, index, doc, *, file_name=None, anonymous=False, now=None):
    """file_name n'est jamais enregistré (il peut contenir un nom de joueur ou de boutique) :
    l'import est tracé par son identifiant (run_id) et l'empreinte SHA-256 de son contenu."""
    errs = validate(doc)
    if errs:
        raise ImportError_("; ".join(errs))
    src = require_allowed(store, doc["source_id"])
    if src["kind"] != "manual" and not doc.get("source_ref"):
        raise ImportError_("source_ref (adresse de la page d'origine) obligatoire pour cette source")
    canon = json.dumps(doc, ensure_ascii=False, sort_keys=True)
    run_id = "r_" + _h(canon, n=12)
    input_sha256 = hashlib.sha256(canon.encode()).hexdigest()   # traçabilité sans nom de fichier
    if store.get("import_runs", run_id):
        return {"run_id": run_id, "status": "already_imported", "warnings": [], "counts": {}}
    key = None if anonymous else get_key()
    with store.transaction():
        return _run(store, index, doc, src, run_id, input_sha256, key, now or datetime.date.today().isoformat())


def _run(store, index, doc, src, run_id, input_sha256, key, now):
    collected = _date(doc["collected_at"], "collected_at")
    tdoc = doc["tournament"]
    tdate = _date(tdoc["date"], "tournament.date")
    warnings = []
    if collected < tdate:
        warnings.append("date de collecte antérieure à la date du tournoi")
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
    if found and found["level"] in ("certain", "probable"):
        t = found["target"]
        best = found["candidates"][0]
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
                             "merged": None, "level": found["level"], "score": best["score"],
                             "reasons": best["reasons"], "to_confirm": found["level"] == "probable",
                             "conflicts": [], "at": now})
        counts["tournaments_merged"] += 1
    else:
        tid = "t_" + _h(src["id"], doc.get("source_event_id") or "", new_t["name_norm"], tdate, tdoc["format"], n=12)
        if store.get("tournaments", tid):
            tid = "t_" + _h(tid, run_id, n=12)
        t = dict(new_t, id=tid, status="active", merged_into=None, sources=[prov])
        if found:  # incertain ou ambigu : pas de fusion, validation manuelle obligatoire
            t["status"] = "pending_review"
            review = {"id": "v_" + _h(tid, run_id, n=12), "tournament_id": tid, "level": found["level"],
                      "candidates": found["candidates"], "status": "pending", "created_at": now,
                      "decided_at": None, "decision": None, "target": None, "decided_by": None, "note": None}
            store.put("reviews", review)
        store.put("tournaments", t)
        counts["tournaments_new"] += 1

    # ---- 4. participations -------------------------------------------------------------
    by_player = {}       # nom dans le fichier -> entry_id (en mémoire seulement)
    existing = {e["player_id"]: e for e in active(store.all("entries")) if e["tournament_id"] == t["id"] and e.get("player_id")}

    def entry_for(i, ed):
        pid = pseudonym(ed.get("player"), key) if (key and ed.get("player")) else None
        rec = _record(ed.get("record"))
        rank = ed.get("rank")
        if rank is not None and not (isinstance(rank, int) and rank > 0):
            raise ImportError_(f"entrée {i} : rang invalide {rank}")
        deck_id, unresolved, complete = None, [], None
        if ed.get("deck"):
            if isinstance(ed["deck"], str):
                try:
                    cards, unresolved, ignored = index.parse_deck(ed["deck"])
                except DeckError as err:
                    raise ImportError_(f"entrée {i} : {err}")
                if ignored:
                    warnings.append(f"entrée {i} : {len(ignored)} ligne(s) ignorée(s) (titres, texte)")
            else:
                cards = []
                if not isinstance(ed["deck"], list):
                    raise ImportError_(f"entrée {i} : deck doit être un texte ou une liste")
                for j, c in enumerate(ed["deck"]):
                    if not isinstance(c, dict):
                        raise ImportError_(f"entrée {i}, carte {j} : objet attendu")
                    q = _qty(c.get("qty"), f"entrée {i}, carte {j}")
                    cid, origin, why = index.resolve(c.get("name"), c.get("card_id"))
                    if cid:
                        cards.append({"card_id": cid, "qty": q, "id_origin": origin})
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
            else:
                complete = False
        e = None
        if pid and pid in existing:
            e = existing[pid]
            for k, v in (("rank", rank), ("record", rec), ("decklist_id", deck_id)):
                if e.get(k) is None and v is not None:
                    e[k] = v
                    if k == "decklist_id":
                        e["deck_complete"] = complete
                elif v is not None and e.get(k) != v:
                    conflicts.append({"field": f"entry.{k}", "entry": e["id"], "kept": e.get(k), "incoming": v})
            e["sources"].append(prov)
            counts["entries_merged"] += 1
        elif not pid and deck_id:
            for o in active(store.all("entries")):
                if o["tournament_id"] == t["id"] and not o.get("player_id") and o.get("rank") == rank and o.get("decklist_id") == deck_id:
                    e = o
                    o["sources"].append(prov)
                    counts["entries_merged"] += 1
                    break
        if e is None:
            e = {"id": "e_" + _h(run_id, i), "tournament_id": t["id"], "player_id": pid, "rank": rank,
                 "record": rec, "decklist_id": deck_id, "deck_complete": complete,
                 "archetype_id": None, "status": "active", "merged_into": None, "history": [], "sources": [prov]}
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

    if t.get("players") and len([e for e in active(store.all("entries")) if e["tournament_id"] == t["id"]]) > t["players"]:
        warnings.append("plus de participations que de joueurs annoncés")

    # ---- 5. matchs ------------------------------------------------------------------------
    def eid(name, i):
        if name in by_player:
            return by_player[name]
        return entry_for(f"m{i}", {"player": name})["id"]

    for i, md in enumerate(doc.get("matches", [])):
        a, b = md.get("a"), md.get("b")
        if not a:
            raise ImportError_(f"match {i} : joueur A manquant")
        if key is None:
            raise ImportError_("les matchs ont besoin des joueurs : import anonyme impossible")
        if a == b:
            raise ImportError_(f"match {i} : un joueur ne peut pas s'affronter lui-même")
        if not positive_int(md.get("round")):
            raise ImportError_(f"match {i} : numéro de ronde invalide {md.get('round')!r} (entier strictement positif attendu)")
        phase = md.get("phase") or "swiss"
        if phase not in M.PHASES:
            raise ImportError_(f"match {i} : phase invalide « {phase} » ({', '.join(sorted(M.PHASES))})")
        outcome, winner = M.normalize(md.get("result"), md.get("reason"), has_b=bool(b))
        games = M.validate_games(md.get("games"), winner, outcome)
        ea, eb, winner, games = canonical_pair(eid(a, i), eid(b, i) if b else None, winner, games)
        rnd = md.get("round")
        dup = find_match(store, t["id"], phase, rnd, ea, eb)
        if dup:
            counts["matches_duplicate"] += 1
            merge_match_into(dup, outcome, winner, games, [prov], conflicts, f"import {run_id}")
            continue
        store.put("matches", {"id": "m_" + _h(run_id, i), "tournament_id": t["id"], "round": rnd,
                              "phase": phase, "entry_a": ea, "entry_b": eb, "outcome": outcome,
                              "winner": winner, "games": games, "status": "active", "merged_into": None,
                              "history": [], "sources": [prov]})
        counts["matches_new"] += 1

    store.put("import_runs", {"id": run_id, "input_sha256": input_sha256, "source_id": src["id"],
                              "at": now, "tournament_id": t["id"], "counts": counts,
                              "conflicts": conflicts, "warnings": warnings,
                              "review_id": review["id"] if review else None})
    return {"run_id": run_id, "status": "imported", "tournament_id": t["id"], "tournament_status": t["status"],
            "review": review, "counts": counts, "conflicts": conflicts, "warnings": warnings}
