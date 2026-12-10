"""Import normalisé d'un tournoi (format d'entrée « lme-import/2 », décrit dans README.md).

Le format 1 (« lme-import/1 ») est refusé : il se convertit explicitement avec
`cli upgrade-import` (upgrade.py), sans rien deviner.

Étapes :
 1. validation du fichier, puis du jeu de données (le fichier doit déclarer le jeu du dossier) ;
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
from .cards import DeckError
from .dataset import DatasetError, require_importable
from .decks import check_cards
from .decks import validate as validate_deck
from .disputes import open_disputes
from . import identities
from .integrity import check as integrity_check
from .dedup import best_match, deck_fingerprint, functional_fingerprint, norm_title, rejected_lookalikes
from .merge import merge_tournaments
from .pseudo import SCHEME, get_key, pseudonym
from .records import active, canonical_pair, find_match, merge_match_into  # noqa: F401 (réexportés)
from .sources import require_allowed

SCHEMA = "lme-import/2"
STRUCTURE_KEYS = ("rounds", "best_of", "best_of_top", "top_cut")   # toute autre clé est refusée (P5)
LEGACY_SCHEMA = "lme-import/1"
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
    if doc.get("schema") == LEGACY_SCHEMA:
        return [f"format {LEGACY_SCHEMA} refusé : le convertir d'abord avec « python3 -m meta.engine.cli "
                "upgrade-import FICHIER --out NOUVEAU --dataset … --best-of … --draws … »"]
    if doc.get("schema") != SCHEMA:
        errs.append(f"schema doit valoir {SCHEMA}")
    for k in ("source_id", "collected_at", "tournament"):
        if not doc.get(k):
            errs.append(f"champ {k} manquant")
    if "dataset" not in doc:
        errs.append("champ dataset manquant (real, test ou simulation)")
    if not isinstance(doc.get("draws_distinguished"), bool):
        errs.append("champ draws_distinguished manquant ou invalide (true ou false : la source "
                    "distingue-t-elle nul joué et nul volontaire ?)")
    t = doc.get("tournament") or {}
    st = t.get("structure")
    if not isinstance(st, dict):
        errs.append("tournament.structure manquant (best_of obligatoire)")
    else:
        if st.get("best_of") not in M.BEST_OF or isinstance(st.get("best_of"), bool):
            errs.append(f"tournament.structure.best_of invalide ou manquant : {st.get('best_of')!r} (1 ou 3)")
        if "best_of_top" in st and (st["best_of_top"] not in M.BEST_OF or isinstance(st["best_of_top"], bool)):
            errs.append(f"tournament.structure.best_of_top invalide : {st['best_of_top']!r} (1 ou 3)")
        if st.get("rounds") is not None and not positive_int(st["rounds"]):
            errs.append(f"tournament.structure.rounds invalide : {st['rounds']!r}")
        tc = st.get("top_cut")
        if tc is not None and not (isinstance(tc, int) and not isinstance(tc, bool) and tc >= 0):
            errs.append(f"tournament.structure.top_cut invalide : {tc!r} (entier ≥ 0 ; 0 = pas de Top Cut, absent = inconnu)")
        unknown = sorted(set(st) - set(STRUCTURE_KEYS))
        if unknown:
            errs.append(f"tournament.structure : clés inconnues {unknown} (admises : {', '.join(STRUCTURE_KEYS)})")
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


def run_import(store, index, doc, *, file_name=None, anonymous=False, now=None):
    """file_name n'est jamais enregistré (il peut contenir un nom de joueur ou de boutique) :
    l'import est tracé par son identifiant (run_id) et l'empreinte SHA-256 de son contenu."""
    errs = validate(doc)
    if errs:
        raise ImportError_("; ".join(errs))
    try:
        require_importable(store, doc["dataset"])
    except DatasetError as e:
        raise ImportError_(str(e))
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
        # Étape 0 (P1) : un import qui introduirait une erreur d'intégrité nouvelle est refusé ;
        # la transaction restaure alors l'état exact d'avant l'import.
        before = set(integrity_check(store))
        rep = _run(store, index, doc, src, run_id, input_sha256, key, now or datetime.date.today().isoformat())
        new = sorted(set(integrity_check(store)) - before)
        if new:
            raise ImportError_("import refusé, il introduirait des erreurs d'intégrité : " + " ; ".join(new))
        return rep


def _run(store, index, doc, src, run_id, input_sha256, key, now):
    collected = _date(doc["collected_at"], "collected_at")
    tdoc = doc["tournament"]
    tdate = _date(tdoc["date"], "tournament.date")
    warnings = []
    if collected < tdate:
        warnings.append("date de collecte antérieure à la date du tournoi")
    prov = {"source_id": src["id"], "source_ref": doc.get("source_ref"), "collected_at": collected, "import_run": run_id,
            "draws_distinguished": doc["draws_distinguished"]}
    dataset = doc["dataset"]
    draws_distinguished = doc["draws_distinguished"]
    counts = {k: 0 for k in ("tournaments_new", "tournaments_merged", "entries_new", "entries_merged",
                             "decklists_new", "matches_new", "matches_duplicate", "unresolved",
                             "possible_duplicates", "decks_received", "decks_conform")}
    conflicts = []

    # ---- 3. tournoi ------------------------------------------------------------------
    ext = {src["id"]: str(doc["source_event_id"])} if doc.get("source_event_id") else {}
    new_t = {
        "name": tdoc["name"].strip(), "name_norm": norm_title(tdoc["name"]), "date": tdate,
        "format": tdoc["format"], "country": tdoc.get("country"), "organizer": tdoc.get("organizer"),
        "players": tdoc.get("players"), "structure": tdoc["structure"],
        "external_ids": ext, "dataset": dataset,
    }
    found = best_match(new_t, store.all("tournaments"))
    for rj in rejected_lookalikes(new_t, store.all("tournaments")):
        # jamais rapproché d'un tournoi rejeté, jamais réactivé : signalé seulement
        warnings.append(f"ressemble au tournoi rejeté {rj['id']} ({rj['level']}) — motif du rejet : "
                        f"{rj['reason']} ; non rapproché, à vérifier")
    review = None
    # Le tournoi importé est toujours créé à part. S'il correspond de façon certaine ou probable
    # à un tournoi existant, il y est fusionné à la fin de l'import par merge_tournaments(),
    # qui journalise tout et rend la fusion annulable (merge.unmerge).
    tid = "t_" + _h(src["id"], doc.get("source_event_id") or "", new_t["name_norm"], tdate, tdoc["format"], n=12)
    if store.get("tournaments", tid):
        tid = "t_" + _h(tid, run_id, n=12)
    t = dict(new_t, id=tid, status="active", merged_into=None, history=[], sources=[prov])
    if found and found["level"] in ("uncertain", "ambiguous"):  # validation manuelle obligatoire
        t["status"] = "pending_review"
        review = {"id": "v_" + _h(tid, run_id, n=12), "kind": "tournament", "tournament_id": tid,
                  "level": found["level"], "candidates": found["candidates"], "status": "pending",
                  "created_at": now, "decided_at": None, "decision": None, "target": None,
                  "decided_by": None, "note": None, "history": []}
        store.put("reviews", review)
    store.put("tournaments", t)
    counts["tournaments_new"] += 1

    # ---- 4. participations -------------------------------------------------------------
    by_player = {}       # nom dans le fichier -> entry_id (en mémoire seulement)
    canonical = identities.resolver(store)
    existing = {}        # identité établie -> participation, dans ce fichier

    def entry_for(i, ed):
        pid = pseudonym(ed.get("player"), key) if (key and ed.get("player")) else None
        rec = _record(ed.get("record"))
        rank = ed.get("rank")
        if rank is not None and not (isinstance(rank, int) and rank > 0):
            raise ImportError_(f"entrée {i} : rang invalide {rank}")
        deck_id, unresolved, cards = None, [], []
        received = ed.get("deck") is not None and ed.get("deck") != "" and ed.get("deck") != []
        if received:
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
                for c in cards:   # C7 : le sens de chaque carte au moment de l'import
                    c["ckey"] = index.ckey_of(c["card_id"])
                fp = deck_fingerprint(cards)
                deck_id = "d_" + fp[:16]
                old = store.get("decklists", deck_id)
                if old:
                    diff = [f"{c['card_id']} ({c.get('ckey')} -> {index.ckey_of(c['card_id'])})" for c in old["cards"]
                            if c.get("ckey") is not None and c["card_id"] in index.by_id
                            and c["ckey"] != index.ckey_of(c["card_id"])]
                    if diff:
                        raise ImportError_(f"entrée {i} : la base de cartes actuelle ne donne plus le même sens "
                                           f"à cette liste déjà enregistrée ({', '.join(diff)}) : vérifier la base "
                                           "avant d'importer, aucun remappage silencieux")
                else:
                    chk = check_cards(cards, index)
                    store.put("decklists", {"id": deck_id, "fingerprint": fp,
                                            "functional_fingerprint": functional_fingerprint(cards, index),
                                            "cards": cards, "total": chk["total"], "inks": chk["inks"],
                                            "issues": chk["issues"], "first_import_run": run_id})
                    counts["decklists_new"] += 1
        validation = validate_deck(received, cards, unresolved, index)
        if received:
            counts["decks_received"] += 1
            counts["decks_conform"] += validation["conform"]
        deck_fields = {"deck_validation": validation, "deck_complete": validation["complete"]}
        e = existing.get(canonical(pid)) if pid else None
        attach_unresolved = True
        if e is not None:  # même joueur deux fois dans le fichier : réunis, écarts journalisés et contestés
            for k, v in (("rank", rank), ("record", rec)):
                if e.get(k) is None and v is not None:
                    e[k] = v
                elif v is not None and e.get(k) != v:
                    conflicts.append({"field": f"entry.{k}", "entry": e["id"], "kept": e.get(k), "incoming": v})
            if received:
                if not (e.get("deck_validation") or {}).get("received"):
                    e["decklist_id"] = deck_id
                    e.update(deck_fields)
                elif deck_id != e.get("decklist_id") or validation != e.get("deck_validation"):
                    attach_unresolved = False
                    conflicts.append({"field": "entry.decklist_id", "entry": e["id"], "kept": e.get("decklist_id"),
                                      "incoming": deck_id, "incoming_validation": validation})
            warnings.append(f"entrée {i} : même joueur déjà présent dans le fichier")
            counts["entries_merged"] += 1
        if e is None:
            e = {"id": "e_" + _h(run_id, i), "tournament_id": t["id"], "dataset": dataset, "player_id": pid, "rank": rank,
                 "record": rec, "decklist_id": deck_id, **deck_fields,
                 "archetype_id": None, "status": "active", "merged_into": None, "history": [], "sources": [prov]}
            store.put("entries", e)
            counts["entries_new"] += 1
            if pid:
                existing[canonical(pid)] = e
        for u in unresolved:
            store.put("unresolved", {"id": "u_" + _h(run_id, e["id"], u["line"]), "line": u["line"], "qty": u["qty"],
                                     "reason": u["reason"], "tournament_id": t["id"], "entry_id": e["id"],
                                     "source_id": src["id"], "import_run": run_id,
                                     "status": "open" if attach_unresolved else "disputed_incoming"})
            counts["unresolved"] += 1
        if ed.get("player"):
            by_player[ed["player"]] = e["id"]
        return e

    for i, ed in enumerate(doc.get("entries", [])):
        entry_for(i, ed)

    if t.get("players") and len([e for e in active(store.all("entries")) if e["tournament_id"] == t["id"]]) > t["players"]:
        warnings.append("plus de participations que de joueurs annoncés")

    # ---- 5. matchs ------------------------------------------------------------------------
    def eid(name, i, side):
        if name in by_player:
            return by_player[name]
        return entry_for(f"m{i}{side}", {"player": name})["id"]   # joueur cité seulement dans les matchs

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
        outcome, winner = M.normalize(md.get("result"), md.get("reason"), has_b=bool(b),
                                      draws_distinguished=draws_distinguished)
        st = tdoc["structure"]
        best_of = st.get("best_of_top", st["best_of"]) if phase == "top" else st["best_of"]
        games = M.validate_games(md.get("games"), winner, outcome, best_of=best_of)
        ea, eb, winner, games = canonical_pair(eid(a, i, "a"), eid(b, i, "b") if b else None, winner, games)
        rnd = md.get("round")
        dup = find_match(store, t["id"], phase, rnd, ea, eb)
        if dup:
            counts["matches_duplicate"] += 1
            merge_match_into(dup, outcome, winner, games, [prov], conflicts, f"import {run_id}")
            continue
        store.put("matches", {"id": "m_" + _h(run_id, i), "tournament_id": t["id"], "dataset": dataset, "round": rnd,
                              "phase": phase, "entry_a": ea, "entry_b": eb, "outcome": outcome,
                              "winner": winner, "games": games, "status": "active", "merged_into": None,
                              "history": [], "sources": [prov]})
        counts["matches_new"] += 1

    # C5 : les écarts trouvés dans le fichier lui-même deviennent des contestations
    open_disputes(store, conflicts, origin={"import_run": run_id}, now=now)
    merge = None
    if found and found["level"] in ("certain", "probable"):
        best = found["candidates"][0]
        merge = merge_tournaments(store, t["id"], found["target"]["id"], level=found["level"], score=best["score"],
                                  reasons=best["reasons"], by="import", now=now, import_run=run_id,
                                  to_confirm=found["level"] == "probable")
        conflicts.extend(merge["conflicts"])
        st = merge["stats"]
        counts["tournaments_new"] -= 1
        counts["tournaments_merged"] += 1
        counts["entries_new"] -= st["entries_absorbed"]
        counts["entries_merged"] += st["entries_absorbed"]
        counts["matches_new"] -= st["matches_absorbed"]
        counts["matches_duplicate"] += st["matches_absorbed"]
        counts["possible_duplicates"] = st["possible_duplicates"]

    final_t = store.get("tournaments", t["id"])
    target_id = final_t["merged_into"] or t["id"]
    store.put("import_runs", {"id": run_id, "dataset": dataset, "input_sha256": input_sha256, "source_id": src["id"],
                              "card_base": index.base_info(),
                              "pseudo_scheme": None if key is None else SCHEME, "merge_id": merge["id"] if merge else None,
                              "at": now, "tournament_id": target_id, "imported_as": t["id"], "counts": counts,
                              "conflicts": conflicts, "warnings": warnings,
                              "review_id": review["id"] if review else None})
    return {"run_id": run_id, "status": "imported", "tournament_id": target_id, "imported_as": t["id"],
            "tournament_status": store.get("tournaments", target_id)["status"], "merge_id": merge["id"] if merge else None,
            "review": review, "counts": counts, "conflicts": conflicts, "warnings": warnings}
