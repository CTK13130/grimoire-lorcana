"""Fusions journalisées et annulables (corrections C2 et C3).

Toute fusion — automatique à l'import (certain / probable) ou décidée à la main — passe par
merge_tournaments(). Une fusion de deux participations décidée à la main passe par
merge_entries(). Chaque fusion écrit dans `merges` :
  - log[] : pour chaque enregistrement touché, son état exact AVANT la fusion et l'empreinte
    de son état APRÈS la fusion ;
  - target_before / target_after : champs du tournoi cible modifiés par la fusion (dont la date
    et la structure : rondes, Top Cut, BO du Top Cut) ;
  - name_variants : noms différents des deux sources (pas de contestation, la variante reste
    aussi sur le tournoi absorbé) ;
  - created_reviews[] : demandes de validation créées par la fusion ;
  - status : applied | undone.

unmerge() restaure les états « avant » enregistrés, y compris le statut exact du tournoi absorbé
(« en attente » s'il l'était avant une fusion décidée à la main, « actif » après une fusion
automatique à l'import). La demande de validation à l'origine de la fusion est rouverte : sa
décision précédente est copiée dans un événement « reopened » de son historique. Il refuse, avec
la liste des raisons,
toute annulation qui pourrait perdre ou corrompre des données :
  - un enregistrement touché par la fusion a été modifié depuis (import, décision, autre fusion) ;
  - un enregistrement ajouté après la fusion référence une participation qu'il faudrait déplacer ;
  - le tournoi cible a lui-même été fusionné depuis (annuler d'abord cette fusion-là) ;
  - un champ du tournoi cible posé par la fusion a été modifié depuis ;
  - la fusion n'a pas de journal (fusion antérieure au mécanisme d'annulation) ;
  - la demande de validation d'origine a disparu, n'est plus décidée ou ne vise plus cette fusion ;
  - un des deux tournois a été rejeté depuis (statut définitif).
Les données ajoutées au tournoi cible après la fusion, sans lien avec elle, restent en place.
Divergences entre sources (P5) : date, joueurs, pays, organisateur et chaque clé de structure
(rounds, top_cut, best_of_top) sont comparés ; une valeur absente est complétée (journalisée,
annulable), une valeur différente ouvre une contestation (valeur existante conservée, valeur
entrante dans la contestation) ; aucune n'est choisie automatiquement. Deux formats ou deux
best_of différents ne sont jamais fusionnés. Un tournoi rejeté n'est jamais fusionné, ni comme
source ni comme cible. Un tournoi en attente de validation n'est fusionné que par la décision de
sa propre demande (review_id).
Rien n'est supprimé : chaque enregistrement restauré garde son historique, complété d'un
événement « unmerge », et la fusion annulée reste dans `merges` avec status = "undone".
L'intégrité complète est vérifiée après l'opération ; en cas d'échec tout est annulé.

Participations sans identité établie (C3)
-----------------------------------------
Deux participations ne sont réunies automatiquement que si leur identité est établie :
même pseudonyme, ou pseudonymes déclarés équivalents dans identity_links. Le rang et la
decklist ne suffisent jamais (deux joueurs peuvent être ex aequo avec la même liste). Une
participation qui ressemble à une participation du tournoi cible (même rang, listes compatibles)
est conservée séparément, marquée `possible_duplicate_review`, et une demande de validation
(kind = "entry") est créée.
"""
import copy
import datetime
import hashlib

from . import identities
from .disputes import cancel as cancel_dispute
from .disputes import open_disputes
from .integrity import check as integrity_check
from .records import active, canonical_pair, find_match, merge_match_into, rec_hash

ENTRY_FIELDS = ("rank", "record")
STRUCTURE_FIELDS = ("rounds", "top_cut", "best_of_top")      # best_of : égalité exigée pour fusionner
SNAP_FIELDS = ("date", "country", "organizer", "players", "structure", "external_ids", "sources", "disputes")
DECK_FIELDS = ("decklist_id", "deck_validation", "deck_complete")
TOURNAMENT_FIELDS = ("date", "country", "organizer", "players")


class MergeError(ValueError):
    pass


class UnmergeRefused(ValueError):
    def __init__(self, problems):
        self.problems = problems
        super().__init__("annulation refusée :\n- " + "\n- ".join(problems))


def _h(*parts, n=12):
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:n]


class MergeLog:
    """Mémorise l'état avant modification de chaque enregistrement touché."""

    def __init__(self, store):
        self.store = store
        self.before = {}

    def touch(self, table, rec):
        k = (table, rec["id"])
        if k not in self.before:
            self.before[k] = copy.deepcopy(rec)
        return rec

    def payload(self):
        out = []
        for (table, id_), before in sorted(self.before.items()):
            out.append({"table": table, "id": id_, "before": before,
                        "after_hash": rec_hash(self.store.get(table, id_))})
        return out


# ---------------------------------------------------------------- briques communes ----
def absorb_entry(log, e, twin, conflicts, event):
    """La participation e est réunie dans twin (même identité établie). e est conservée (merged)."""
    log.touch("entries", e)
    log.touch("entries", twin)
    for k in ENTRY_FIELDS:
        if twin.get(k) is None and e.get(k) is not None:
            twin[k] = e[k]
        elif e.get(k) is not None and twin.get(k) != e[k]:
            conflicts.append({"field": f"entry.{k}", "entry": twin["id"], "absorbed": e["id"],
                              "kept": twin.get(k), "incoming": e[k]})
    # la liste et sa validation vont ensemble (C6) : jamais un champ sans les autres
    e_has = bool((e.get("deck_validation") or {}).get("received") or e.get("decklist_id"))
    t_has = bool((twin.get("deck_validation") or {}).get("received") or twin.get("decklist_id"))
    if e_has and not t_has:
        for k in DECK_FIELDS:
            twin[k] = copy.deepcopy(e.get(k))
    elif e_has and t_has and (e.get("decklist_id") != twin.get("decklist_id")
                              or e.get("deck_validation") != twin.get("deck_validation")):
        conflicts.append({"field": "entry.decklist_id", "entry": twin["id"], "absorbed": e["id"],
                          "kept": twin.get("decklist_id"), "incoming": e.get("decklist_id")})
    twin["sources"].extend(s for s in e["sources"] if s not in twin["sources"])
    twin.setdefault("history", []).append(dict(event, event="absorbed_entry", entry=e["id"]))
    e["status"], e["merged_into"] = "merged", twin["id"]
    e.setdefault("history", []).append(dict(event, event="absorbed_into", entry=twin["id"]))


def reattach_matches(store, log, matches, tournament_id, remap, conflicts, event, origin):
    """Rattache des matchs à tournament_id avec les participations remappées ; réunit les doublons."""
    moved = absorbed = 0
    for m in matches:
        a = remap.get(m["entry_a"], m["entry_a"])
        b = remap.get(m["entry_b"], m["entry_b"]) if m.get("entry_b") else None
        if a == b:
            raise MergeError(f"fusion impossible : le match {m['id']} opposerait un joueur à lui-même")
        a, b, winner, games = canonical_pair(a, b, m["winner"], m.get("games"))
        dup = find_match(store, tournament_id, m.get("phase"), m.get("round"), a, b, exclude=m["id"])
        log.touch("matches", m)
        if dup:
            log.touch("matches", dup)
            merge_match_into(dup, m["outcome"], winner, games, m["sources"], conflicts, origin)
            dup.setdefault("history", []).append(dict(event, event="absorbed_match", match=m["id"]))
            m["status"], m["merged_into"] = "merged", dup["id"]
            m.setdefault("history", []).append(dict(event, event="absorbed_into", match=dup["id"]))
            absorbed += 1
        else:
            m.update(tournament_id=tournament_id, entry_a=a, entry_b=b, winner=winner, games=games)
            m.setdefault("history", []).append(event)
            moved += 1
    return moved, absorbed


def _dup_reasons(e, d):
    r = [f"même rang ({e['rank']})"]
    if e.get("decklist_id") and e.get("decklist_id") == d.get("decklist_id"):
        r.append("même decklist")
    elif not e.get("decklist_id") or not d.get("decklist_id"):
        r.append("decklist absente d'un côté")
    r.append("identité non établie" if not (e.get("player_id") and d.get("player_id")) else "pseudonymes différents")
    return r


def possible_duplicates(e, candidates, canonical):
    """Participations du tournoi cible qui pourraient être la même que e, sans preuve d'identité."""
    out = []
    for d in candidates:
        if d["id"] == e["id"] or e.get("rank") is None or d.get("rank") != e.get("rank"):
            continue
        if e.get("decklist_id") and d.get("decklist_id") and e["decklist_id"] != d["decklist_id"]:
            continue
        if e.get("player_id") and d.get("player_id") and canonical(e["player_id"]) == canonical(d["player_id"]):
            continue
        out.append(d)
    return out


# ---------------------------------------------------------------- fusion de tournois ----
def _no_new_integrity_errors(store, op, *args, **kw):
    """Étape 0 (P1) : exécute op dans une transaction et refuse toute fusion qui introduit une
    erreur d'intégrité nouvelle (comparaison avant / après). En cas de refus, tout est annulé."""
    with store.transaction():
        before = set(integrity_check(store))
        rec = op(store, *args, **kw)
        new = sorted(set(integrity_check(store)) - before)
        if new:
            raise MergeError("fusion refusée, elle introduirait des erreurs d'intégrité :\n- " + "\n- ".join(new))
        return rec


def merge_tournaments(store, src_id, dst_id, **kw):
    """Fusionne le tournoi src_id dans dst_id (voir _merge_tournaments). Refusée, sans aucune
    modification, si elle introduit une erreur d'intégrité."""
    return _no_new_integrity_errors(store, _merge_tournaments, src_id, dst_id, **kw)


def merge_entries(store, entry_id, twin_id, **kw):
    """Réunit deux participations (voir _merge_entries). Refusée, sans aucune modification, si
    elle introduit une erreur d'intégrité (par exemple un joueur deux fois dans la même ronde)."""
    return _no_new_integrity_errors(store, _merge_entries, entry_id, twin_id, **kw)


def _merge_tournaments(store, src_id, dst_id, *, level, score, reasons, by, now=None,
                       import_run=None, review_id=None, to_confirm=False):
    now = now or datetime.date.today().isoformat()
    src, dst = store.get("tournaments", src_id), store.get("tournaments", dst_id)
    if not src or not dst or src_id == dst_id:
        raise MergeError("tournois source et cible invalides")
    if src.get("status") == "rejected":
        raise MergeError(f"le tournoi {src_id} est rejeté : aucune fusion possible (statut définitif)")
    if dst.get("status") == "rejected":
        raise MergeError(f"le tournoi cible {dst_id} est rejeté : aucune fusion possible (statut définitif)")
    if dst.get("status") != "active":
        raise MergeError(f"le tournoi cible {dst_id} n'est pas actif (fusionné ou en attente)")
    if src.get("status") not in ("active", "pending_review"):
        raise MergeError(f"le tournoi {src_id} n'est pas fusionnable (statut {src.get('status')})")
    if src.get("status") == "pending_review":
        rv = store.get("reviews", review_id) if review_id else None
        if not rv or rv.get("kind", "tournament") != "tournament" or rv.get("tournament_id") != src_id:
            raise MergeError(f"le tournoi {src_id} attend une décision : le fusionner par sa demande de validation")
    if src.get("dataset") != dst.get("dataset"):   # étape 0 : jamais de fusion entre jeux de données
        raise MergeError(f"fusion refusée : jeux de données différents ({src.get('dataset')} / {dst.get('dataset')})")
    if src.get("format") != dst.get("format"):
        raise MergeError(f"fusion refusée : formats différents ({src.get('format')} / {dst.get('format')})")
    bs, bd = (src.get("structure") or {}).get("best_of"), (dst.get("structure") or {}).get("best_of")
    if bs and bd and bs != bd:
        raise MergeError(f"fusion refusée : nombres de manches différents (BO{bs} / BO{bd}). Corriger le fichier "
                         "erroné et le réimporter, ou décider « distinct » s'il s'agit de deux événements")
    merge_id = "g_" + _h(src_id, dst_id, import_run or review_id or "", now)
    if store.get("merges", merge_id):
        merge_id = "g_" + _h(merge_id, len(store.t["merges"]))
    log = MergeLog(store)
    conflicts, created_reviews = [], []
    stats = {"entries_moved": 0, "entries_absorbed": 0, "matches_moved": 0, "matches_absorbed": 0,
             "possible_duplicates": 0}
    event = {"event": "merged_tournament", "merge": merge_id, "from": src_id, "to": dst_id, "at": now}
    canonical = identities.resolver(store)
    log.touch("tournaments", dst)
    log.touch("tournaments", src)
    target_before = {k: copy.deepcopy(dst.get(k)) for k in SNAP_FIELDS}

    # ---- participations ----
    dst_entries = [e for e in active(store.all("entries")) if e["tournament_id"] == dst_id]
    by_ident = {canonical(e["player_id"]): e for e in dst_entries if e.get("player_id")}
    remap, to_review = {}, []
    for e in [e for e in active(store.all("entries")) if e["tournament_id"] == src_id]:
        twin = by_ident.get(canonical(e["player_id"])) if e.get("player_id") else None
        if twin:
            absorb_entry(log, e, twin, conflicts, event)
            remap[e["id"]] = twin["id"]
            stats["entries_absorbed"] += 1
            continue
        log.touch("entries", e)
        e["tournament_id"] = dst_id
        e.setdefault("history", []).append(event)
        stats["entries_moved"] += 1
        cands = possible_duplicates(e, dst_entries, canonical)
        if cands:
            to_review.append((e, cands))

    # ---- matchs ----
    src_matches = [m for m in active(store.all("matches")) if m["tournament_id"] == src_id]
    mv, ab = reattach_matches(store, log, src_matches, dst_id, remap, conflicts, event, f"fusion {merge_id}")
    stats["matches_moved"], stats["matches_absorbed"] = mv, ab

    # ---- cartes non reconnues ----
    for u in store.all("unresolved"):
        if u["tournament_id"] == src_id:
            log.touch("unresolved", u)
            u["tournament_id"] = dst_id
            u["entry_id"] = remap.get(u["entry_id"], u["entry_id"])

    # ---- doublons possibles de participations : jamais fusionnés sans décision humaine ----
    for e, cands in to_review:
        rid = "v_" + _h(merge_id, e["id"])
        store.put("reviews", {"id": rid, "kind": "entry", "tournament_id": dst_id, "entry_id": e["id"],
                              "level": "possible_duplicate", "merge_id": merge_id,
                              "candidates": [{"id": d["id"], "reasons": _dup_reasons(e, d)} for d in cands],
                              "status": "pending", "created_at": now, "decided_at": None, "decision": None,
                              "target": None, "decided_by": None, "note": None, "history": []})
        e["possible_duplicate_review"] = rid
        created_reviews.append(rid)
        stats["possible_duplicates"] += 1

    # ---- tournoi ----
    for k in TOURNAMENT_FIELDS:
        if dst.get(k) is None and src.get(k) is not None:
            dst[k] = src[k]
        elif src.get(k) is not None and dst.get(k) != src[k]:
            conflicts.append({"field": f"tournament.{k}", "tournament": dst_id, "kept": dst.get(k), "incoming": src[k]})
    sst, dst_st = src.get("structure") or {}, dst.setdefault("structure", {})
    for k in STRUCTURE_FIELDS:
        if dst_st.get(k) is None and sst.get(k) is not None:
            dst_st[k] = sst[k]
        elif sst.get(k) is not None and dst_st.get(k) != sst[k]:
            conflicts.append({"field": f"tournament.structure.{k}", "tournament": dst_id,
                              "kept": dst_st.get(k), "incoming": sst[k]})
    name_variants = [dst.get("name"), src.get("name")] if src.get("name") != dst.get("name") else []
    for s in src["sources"]:
        if s not in dst["sources"]:
            dst["sources"].append(s)
    for k, v in (src.get("external_ids") or {}).items():
        if k in dst["external_ids"] and dst["external_ids"][k] != v:
            conflicts.append({"field": f"tournament.external_ids.{k}", "tournament": dst_id,
                              "kept": dst["external_ids"][k], "incoming": v})
        else:
            dst["external_ids"][k] = v
    dst.setdefault("history", []).append(dict(event, event="absorbed_tournament"))
    created_disputes = open_disputes(store, conflicts, origin={"merge": merge_id}, now=now, log=log)
    src["status"], src["merged_into"] = "merged", dst_id
    src.setdefault("history", []).append(event)

    rec = {"id": merge_id, "kind": "tournament", "status": "applied", "import_run": import_run, "review": review_id,
           "target": dst_id, "merged": src_id, "level": level, "score": score, "reasons": reasons,
           "to_confirm": to_confirm, "conflicts": conflicts, "stats": stats, "at": now, "by": by,
           "target_before": target_before,
           "target_after": {k: copy.deepcopy(dst.get(k)) for k in SNAP_FIELDS},
           "name_variants": name_variants,
           "created_reviews": created_reviews, "created_links": [], "created_disputes": created_disputes,
           "log": log.payload(),
           "undone_at": None, "undone_by": None, "undo_reason": None}
    store.put("merges", rec)
    return rec


# ------------------------------------------------- fusion de deux participations ----
def _merge_entries(store, entry_id, twin_id, *, by, now=None, review_id=None, link_identities=True):
    """Décision humaine : deux participations d'un même tournoi sont le même joueur."""
    now = now or datetime.date.today().isoformat()
    e, twin = store.get("entries", entry_id), store.get("entries", twin_id)
    if not e or not twin or e["id"] == twin["id"]:
        raise MergeError("participations invalides")
    if e.get("status", "active") != "active" or twin.get("status", "active") != "active":
        raise MergeError("les deux participations doivent être actives")
    if e["tournament_id"] != twin["tournament_id"]:
        raise MergeError("les deux participations ne sont pas dans le même tournoi")
    if (store.get("tournaments", e["tournament_id"]) or {}).get("status") == "rejected":
        raise MergeError(f"le tournoi {e['tournament_id']} est rejeté : aucune fusion possible (statut définitif)")
    merge_id = "g_" + _h("entry", entry_id, twin_id, review_id or "", now)
    log, conflicts = MergeLog(store), []
    event = {"event": "merged_entry", "merge": merge_id, "at": now}
    absorb_entry(log, e, twin, conflicts, event)
    tid = twin["tournament_id"]
    ms = [m for m in active(store.all("matches")) if m["tournament_id"] == tid and entry_id in (m["entry_a"], m.get("entry_b"))]
    mv, ab = reattach_matches(store, log, ms, tid, {entry_id: twin["id"]}, conflicts, event, f"fusion {merge_id}")
    for u in store.all("unresolved"):
        if u["entry_id"] == entry_id:
            log.touch("unresolved", u)
            u["entry_id"] = twin["id"]
    created_disputes = open_disputes(store, conflicts, origin={"merge": merge_id}, now=now, log=log)
    created_links = []
    if link_identities and e.get("player_id") and twin.get("player_id") and e["player_id"] != twin["player_id"]:
        lid = identities.link_id(e["player_id"], twin["player_id"])
        existed = store.get("identity_links", lid)
        if existed:
            log.touch("identity_links", existed)
        identities.link(store, e["player_id"], twin["player_id"], by=by, note=f"décision {review_id or merge_id}", now=now)
        if not existed:
            created_links.append(lid)
    rec = {"id": merge_id, "kind": "entry", "status": "applied", "import_run": None, "review": review_id,
           "target": twin["id"], "merged": e["id"], "tournament_id": tid, "level": "manual", "score": None,
           "reasons": ["décision humaine : même joueur"], "to_confirm": False, "conflicts": conflicts,
           "stats": {"matches_moved": mv, "matches_absorbed": ab}, "at": now, "by": by,
           "target_before": None, "target_after": None, "created_reviews": [], "created_links": created_links,
           "created_disputes": created_disputes,
           "log": log.payload(), "undone_at": None, "undone_by": None, "undo_reason": None}
    store.put("merges", rec)
    return rec


# ------------------------------------------------------------------- annulation ----
def _src_before(g):
    return next((i["before"] for i in g.get("log", []) if i["table"] == "tournaments" and i["id"] == g["merged"]), None)


def _review_problems(store, g):
    """Correction 1 : la demande de validation d'origine doit pouvoir être rouverte telle quelle."""
    before = _src_before(g)
    if before is None:
        return [f"état d'avant la fusion du tournoi {g['merged']} absent du journal"]
    was_pending = before.get("status") == "pending_review"
    if not g.get("review"):
        return [f"le tournoi {g['merged']} était en attente avant la fusion, mais aucune demande n'est liée "
                "à celle-ci : annulation automatique impossible"] if was_pending else []
    r = store.get("reviews", g["review"])
    if not was_pending:
        return [f"la fusion {g['id']} vient de la demande {g['review']} alors que le tournoi {g['merged']} "
                "n'était pas en attente : données incohérentes"]
    if not r:
        return [f"la demande {g['review']}, à l'origine de la fusion, a disparu"]
    if r.get("kind", "tournament") != "tournament" or r.get("tournament_id") != g["merged"]:
        return [f"la demande {g['review']} ne vise plus le tournoi {g['merged']}"]
    if r.get("status") != "decided" or r.get("decision") != "merge" or r.get("merge_id") != g["id"]:
        return [f"la demande {g['review']} n'est plus décidée par cette fusion "
                f"(statut {r.get('status')}, décision {r.get('decision')})"]
    return []


def reopen_review(r, *, now, by):
    """Rouvre une demande décidée : la décision précédente est copiée dans l'historique, rien
    n'est perdu (décision, cible, auteur, date, note, fusion, conflits)."""
    r.setdefault("history", []).append({
        "event": "reopened", "at": now, "by": by,
        "previous": copy.deepcopy({k: r.get(k) for k in ("decision", "target", "decided_by", "decided_at",
                                                          "note", "merge_id", "conflicts")})})
    r.update(status="pending", decision=None, target=None, decided_by=None, decided_at=None,
             note=None, merge_id=None, conflicts=[])


def unmerge_problems(store, g):
    problems = []
    if g.get("status", "applied") != "applied":
        return [f"la fusion {g['id']} n'est pas active (statut {g.get('status')})"]
    if "log" not in g:
        return [f"la fusion {g['id']} a été faite avant la journalisation : annulation automatique impossible"]
    logged = {(i["table"], i["id"]) for i in g["log"]}
    kind = g.get("kind", "tournament")
    if kind == "tournament":
        src, dst = store.get("tournaments", g["merged"]), store.get("tournaments", g["target"])
        for t in (src, dst):
            if t and t.get("status") == "rejected":
                problems.append(f"le tournoi {t['id']} est rejeté : statut définitif, annulation impossible")
        problems += _review_problems(store, g)
        if not src or src.get("status") != "merged" or src.get("merged_into") != g["target"]:
            problems.append(f"le tournoi {g['merged']} n'est plus fusionné dans {g['target']}")
        if not dst:
            problems.append(f"tournoi cible {g['target']} introuvable")
        elif dst.get("status") == "merged":
            problems.append(f"le tournoi cible {g['target']} a été fusionné depuis dans {dst.get('merged_into')} : "
                            "annuler d'abord cette fusion")
        elif dst.get("status") != "active":
            if dst.get("status") != "rejected":
                problems.append(f"le tournoi cible {g['target']} n'est pas actif (statut {dst.get('status')})")
        else:
            ta, tb = g["target_after"], g["target_before"]
            for k in TOURNAMENT_FIELDS:
                if ta.get(k) != tb.get(k) and dst.get(k) != ta.get(k):
                    problems.append(f"le champ {k} du tournoi cible a été modifié depuis la fusion")
            sa, sb, sd = ta.get("structure") or {}, tb.get("structure") or {}, dst.get("structure") or {}
            for k in STRUCTURE_FIELDS:
                if sa.get(k) != sb.get(k) and sd.get(k) != sa.get(k):
                    problems.append(f"le champ structure.{k} du tournoi cible a été modifié depuis la fusion")
            for k, v in ta["external_ids"].items():
                if tb["external_ids"].get(k) != v and dst["external_ids"].get(k) != v:
                    problems.append(f"l'identifiant externe {k} du tournoi cible a été modifié depuis la fusion")
    elif (store.get("tournaments", g.get("tournament_id")) or {}).get("status") == "rejected":
        problems.append(f"le tournoi {g.get('tournament_id')} est rejeté : statut définitif, annulation impossible")
    for item in g["log"]:
        if item["table"] == "tournaments":
            continue
        cur = store.get(item["table"], item["id"])
        if cur is None:
            problems.append(f"{item['id']} a disparu depuis la fusion")
        elif rec_hash(cur) != item["after_hash"]:
            runs = sorted({s.get("import_run") for s in cur.get("sources", []) if s.get("import_run")} -
                          {s.get("import_run") for s in (item["before"] or {}).get("sources", [])})
            problems.append(f"{item['id']} a été modifié depuis la fusion" + (f" (imports {', '.join(runs)})" if runs else ""))
    # enregistrements ajoutés après la fusion qui référencent une participation à déplacer
    to_move = {i["id"] for i in g["log"] if i["table"] == "entries" and i["before"] and
               (i["before"]["tournament_id"] != (store.get("entries", i["id"]) or {}).get("tournament_id")
                or i["before"].get("status", "active") != (store.get("entries", i["id"]) or {}).get("status", "active"))}
    for m in active(store.all("matches")):
        if ("matches", m["id"]) not in logged and (m["entry_a"] in to_move or m.get("entry_b") in to_move):
            problems.append(f"le match {m['id']}, ajouté après la fusion, référence la participation "
                            f"{m['entry_a'] if m['entry_a'] in to_move else m['entry_b']} qu'il faudrait restaurer")
    for r in store.all("reviews"):
        if r["status"] == "pending" and r.get("kind") == "entry" and r["id"] not in g.get("created_reviews", []):
            refs = {r["entry_id"]} | {c["id"] for c in r["candidates"]}
            if refs & to_move:
                problems.append(f"la demande {r['id']}, créée après la fusion, concerne une participation à restaurer")
    for did in g.get("created_disputes", []):
        d = store.get("disputes", did)
        if not d or d["status"] != "open":
            problems.append(f"la contestation {did}, créée par la fusion, a été tranchée depuis : "
                            "annulation impossible sans perdre cette décision")
    for lid in g.get("created_links", []):
        lk = store.get("identity_links", lid)
        if not lk or lk["status"] != "active" or len(lk["history"]) != 1:
            problems.append(f"l'équivalence {lid} a été modifiée depuis la fusion")
    return problems


def unmerge(store, merge_id, *, by, reason, now=None, integrity=None):
    """Annule une fusion. integrity(store) -> liste d'erreurs (vérifiée avant et après)."""
    if not by or not reason:
        raise MergeError("auteur et motif de l'annulation obligatoires")
    now = now or datetime.date.today().isoformat()
    g = store.get("merges", merge_id)
    if not g:
        raise MergeError(f"fusion inconnue : {merge_id}")
    with store.transaction():
        if integrity:
            errs = integrity(store)
            if errs:
                raise UnmergeRefused(["données incohérentes avant l'annulation : " + e for e in errs])
        problems = unmerge_problems(store, g)
        if problems:
            raise UnmergeRefused(problems)
        event = {"event": "unmerge", "merge": merge_id, "at": now, "by": by, "reason": reason}
        for item in g["log"]:
            if item["table"] == "tournaments":
                continue
            cur = store.get(item["table"], item["id"])
            restored = copy.deepcopy(item["before"])
            if "history" in cur or "history" in restored:
                restored["history"] = list(cur.get("history", [])) + [event]
            store.put(item["table"], restored)
        if g.get("kind", "tournament") == "tournament":
            dst, src = store.get("tournaments", g["target"]), store.get("tournaments", g["merged"])
            ta, tb = g["target_after"], g["target_before"]
            for k in TOURNAMENT_FIELDS:
                if ta.get(k) != tb.get(k):
                    dst[k] = tb.get(k)
            sa, sb = ta.get("structure") or {}, tb.get("structure") or {}
            for k in STRUCTURE_FIELDS:
                if sa.get(k) != sb.get(k):
                    if k in sb:
                        dst.setdefault("structure", {})[k] = sb[k]
                    else:
                        dst.get("structure", {}).pop(k, None)
            for k, v in ta["external_ids"].items():
                if tb["external_ids"].get(k) != v:
                    if k in tb["external_ids"]:
                        dst["external_ids"][k] = tb["external_ids"][k]
                    else:
                        del dst["external_ids"][k]
            added = [s for s in ta["sources"] if s not in tb["sources"]]
            dst["sources"] = [s for s in dst["sources"] if s not in added]
            dst.setdefault("history", []).append(event)
            # correction 1 : statut exact d'avant la fusion (pending_review ou active), jamais forcé
            restored = copy.deepcopy(_src_before(g))
            restored["history"] = list(src.get("history", [])) + [event]
            store.put("tournaments", restored)
        for rid in g.get("created_reviews", []):
            r = store.get("reviews", rid)
            if r and r["status"] == "pending":
                r["status"] = "cancelled"
            if r:
                r.setdefault("history", []).append(event)
        for did in g.get("created_disputes", []):
            cancel_dispute(store, did, reason=f"annulation de {merge_id} : {reason}", now=now)
        if g.get("kind", "tournament") == "tournament":
            # contestations du tournoi cible créées par la fusion : plus ouvertes, retirées de sa liste
            created = set(g.get("created_disputes", []))
            dst = store.get("tournaments", g["target"])
            if "disputes" in dst:
                kept = [d for d in dst["disputes"] if d not in created]
                if kept or (g.get("target_before") or {}).get("disputes") is not None:
                    dst["disputes"] = kept
                else:
                    del dst["disputes"]                 # absent avant la fusion : état exact restauré
        for lid in g.get("created_links", []):
            identities.revoke(store, lid, by=by, reason=f"annulation de {merge_id} : {reason}", now=now)
        if g.get("review"):
            r = store.get("reviews", g["review"])
            if r:
                r.setdefault("history", []).append(event)
                if r["status"] == "decided":
                    # S5 et correction 1 : la décision (« même joueur » ou « même tournoi ») est
                    # annulée, le doute revient — la demande est rouverte, décision précédente
                    # conservée dans l'historique
                    reopen_review(r, now=now, by=by)
        g.update(status="undone", undone_at=now, undone_by=by, undo_reason=reason)
        if integrity:
            errs = integrity(store)
            if errs:
                raise UnmergeRefused(["l'annulation produirait des données incohérentes : " + e for e in errs])
        return g
