"""Contrôle d'intégrité de meta/db/ (références, statuts, doublons, sources, identités).

check(store, index=None) -> liste d'erreurs (vide si tout est cohérent).
warnings(store) -> avertissements qui ne bloquent pas (rondes manquantes, S10).

Étape 0 : jeu de données du dossier et de chaque enregistrement, table des périodes, nombre de
manches (BO1 / BO3), types de nuls, rondes (une participation au plus une fois par ronde et par
phase ; ronde suisse au-delà du nombre de rondes annoncé).
Avec un index de cartes, vérifie aussi que chaque carte des decklists existe dans la base et
qu'aucune n'a changé de sens depuis son import (C7 : divergence = erreur, jamais corrigée en
silence). Les listes antérieures à la conservation du ckey restent lisibles (pas d'erreur).
"""
from . import identities
from . import matches as M
from .cards import divergences
from .dataset import check_store
from .periods import validate_table
from .identities import PID
from .sources import validate_source


def check(store, index=None):
    errs = []
    T = store.t
    errs += check_store(store)          # étape 0 : jeu de données
    errs += validate_table(store)       # étape 0 : périodes
    errs += _check_step0(store)
    for s in store.all("sources"):
        errs += validate_source(s)
    for t in store.all("tournaments"):
        for p in t["sources"]:
            if p["source_id"] not in T["sources"]:
                errs.append(f"{t['id']} : source inconnue {p['source_id']}")
        if t.get("status") == "merged" and t.get("merged_into") not in T["tournaments"]:
            errs.append(f"{t['id']} : fusionné dans un tournoi inconnu")
        if t.get("status") == "merged" and T["tournaments"].get(t.get("merged_into"), {}).get("status") == "merged":
            pass  # chaîne de fusions autorisée (la cible a elle-même été fusionnée plus tard)
    for e in store.all("entries"):
        if e["tournament_id"] not in T["tournaments"]:
            errs.append(f"{e['id']} : tournoi inconnu")
        if e.get("decklist_id") and e["decklist_id"] not in T["decklists"]:
            errs.append(f"{e['id']} : decklist inconnue")
        if e.get("player_id") and not PID.match(e["player_id"]):
            errs.append(f"{e['id']} : pseudonyme mal formé")
    if index is not None:
        for dv in divergences(store, index):
            if dv["kind"] == "missing":
                errs.append(f"{dv['decklist']} : carte {dv['card_id']} absente de la base")
            elif dv["kind"] == "remapped":
                errs.append(f"{dv['decklist']} : divergence de la base de cartes, {dv['card_id']} était "
                            f"« {dv['stored']} » à l'import et vaut « {dv['current']} » aujourd'hui")
    # C5 : contestations et données visées se répondent
    for d in store.all("disputes"):
        for t in d["records"]:
            rec = T.get(t["table"], {}).get(t["id"])
            if rec is None:
                errs.append(f"{d['id']} : vise un enregistrement inconnu {t['id']}")
            elif d["status"] == "open" and d["id"] not in rec.get("disputes", []):
                errs.append(f"{d['id']} : contestation ouverte non marquée sur {t['id']}")
    for name in ("tournaments", "entries", "matches"):
        for r in store.all(name):
            for did in r.get("disputes", []):
                d = T["disputes"].get(did)
                if not d or d["status"] != "open":
                    errs.append(f"{r['id']} : marqué par une contestation absente ou close {did}")
    # C6 : cohérence de la validation des listes
    for e in store.all("entries"):
        v = e.get("deck_validation")
        if v is None:
            continue
        if v.get("conform") and not v.get("complete"):
            errs.append(f"{e['id']} : liste conforme mais incomplète")
        if v.get("complete") and not v.get("received"):
            errs.append(f"{e['id']} : liste complète mais non reçue")
        if e.get("deck_complete") is not None and e.get("deck_complete") != v.get("complete"):
            errs.append(f"{e['id']} : deck_complete incohérent avec la validation")
    for m in store.all("matches"):
        if m["tournament_id"] not in T["tournaments"]:
            errs.append(f"{m['id']} : tournoi inconnu")
        for k in ("entry_a", "entry_b"):
            if m.get(k) and m[k] not in T["entries"]:
                errs.append(f"{m['id']} : {k} inconnu")
        if m.get("status", "active") == "active":
            for k in ("entry_a", "entry_b"):
                e = T["entries"].get(m.get(k))
                if e and (e.get("status", "active") != "active" or e["tournament_id"] != m["tournament_id"]):
                    errs.append(f"{m['id']} : {k} n'est pas une participation active du même tournoi")
    for name in ("entries", "matches"):
        for r in store.all(name):
            if r.get("status", "active") == "merged" and r.get("merged_into") not in T[name]:
                errs.append(f"{r['id']} : fusionné dans un enregistrement inconnu")
            if r.get("status", "active") == "active":
                t = T["tournaments"].get(r["tournament_id"])
                if t and t.get("status") == "merged":
                    errs.append(f"{r['id']} : actif mais rattaché au tournoi fusionné {t['id']}")
    seen = {}
    for m in store.all("matches"):
        if m.get("status", "active") != "active":
            continue
        k = (m["tournament_id"], m.get("phase"), m.get("round"), m["entry_a"], m.get("entry_b"))
        if k in seen:
            errs.append(f"{m['id']} : doublon actif de {seen[k]}")
        seen[k] = m["id"]
    canonical = identities.resolver(store)
    ident = {}
    for e in store.all("entries"):
        if e.get("status", "active") == "active" and e.get("player_id"):
            k = (e["tournament_id"], canonical(e["player_id"]))
            if k in ident:
                errs.append(f"{e['id']} : même joueur que {ident[k]} dans le même tournoi")
            ident[k] = e["id"]
    for r in store.all("reviews"):
        if r.get("kind", "tournament") == "tournament":
            if r["tournament_id"] not in T["tournaments"]:
                errs.append(f"{r['id']} : tournoi inconnu")
        else:
            for x in [r["entry_id"]] + [c["id"] for c in r["candidates"]]:
                if x not in T["entries"]:
                    errs.append(f"{r['id']} : participation inconnue {x}")
    for g in store.all("merges"):
        if g.get("kind", "tournament") != "tournament":
            continue
        src = T["tournaments"].get(g.get("merged"))
        if g.get("merged") and not src:
            errs.append(f"{g['id']} : tournoi fusionné inconnu")
        elif src and g.get("status", "applied") == "applied" and (src.get("status") != "merged" or src.get("merged_into") != g["target"]):
            errs.append(f"{g['id']} : fusion active mais {src['id']} n'est pas fusionné dans {g['target']}")
    for lk in store.all("identity_links"):
        if not PID.match(lk["a"]) or not PID.match(lk["b"]):
            errs.append(f"{lk['id']} : pseudonyme mal formé")
    return errs


def _best_of(t, phase):
    st = (t or {}).get("structure") or {}
    return st.get("best_of_top", st.get("best_of")) if phase == "top" else st.get("best_of")


def _contested_values(store, t, key):
    """Valeurs entrantes des contestations ouvertes sur tournament.structure.<key> (P5)."""
    out = []
    for did in (t or {}).get("disputes", []):
        d = store.get("disputes", did)
        if d and d["status"] == "open" and d["field"] == f"tournament.structure.{key}":
            out.append(d.get("incoming"))
    return out


def _games_ok(store, t, m, win, out):
    """Manches valides pour le BO retenu ou, s'il est contesté, pour l'un des BO en désaccord."""
    phase = m.get("phase")
    candidates = [_best_of(t, phase)]
    if phase == "top":
        candidates += _contested_values(store, t, "best_of_top")
    g = m["games"]
    last = None
    for bo in candidates:
        try:
            M.validate_games([g["a"], g["b"], g.get("draws", 0)], win, out, best_of=bo)
            return None
        except (M.MatchError, KeyError, TypeError) as e:
            last = e
    return last


def _check_step0(store):
    """Nombre de manches, types de nuls et rondes (enregistrements au format 2, porteurs de dataset)."""
    errs = []
    T = store.t
    for t in store.all("tournaments"):
        if t.get("dataset") is None:
            continue    # signalé par check_store (antérieur au format 2)
        st = t.get("structure") or {}
        if st.get("best_of") not in M.BEST_OF or isinstance(st.get("best_of"), bool):
            errs.append(f"{t['id']} : nombre de manches (best_of) absent ou invalide")
        if "best_of_top" in st and st["best_of_top"] not in M.BEST_OF:
            errs.append(f"{t['id']} : best_of_top invalide")
    per_round = {}
    for m in store.all("matches"):
        if m.get("dataset") is None:
            continue
        t = T["tournaments"].get(m["tournament_id"])
        out, win = m.get("outcome"), m.get("winner")
        if out not in M.OUTCOMES:
            errs.append(f"{m['id']} : issue inconnue {out!r}")
        if win == "draw" and out not in M.DRAW_OUTCOMES:
            errs.append(f"{m['id']} : nul avec une issue incohérente ({out})")
        if out in ("intentional_draw", "draw_unspecified") and win != "draw":
            errs.append(f"{m['id']} : issue {out} sans nul")
        manual = (m.get("manual_result") or {}).get("outcome") == out     # décision manuelle tracée
        if win == "draw" and out in ("played", "intentional_draw") and not manual and \
                not any(p.get("draws_distinguished") is True for p in m.get("sources", [])):
            errs.append(f"{m['id']} : nul précisé ({out}) sans source qui distingue les nuls")
        if m.get("games") is not None:
            e = _games_ok(store, t, m, win, out)
            if e is not None:
                errs.append(f"{m['id']} : {e}")
        if m.get("status", "active") != "active":
            continue
        rnd = m.get("round")
        rounds = ((t or {}).get("structure") or {}).get("rounds")
        if isinstance(rounds, int):     # nombre de rondes contesté : la plus grande valeur en désaccord (P5)
            rounds = max([rounds] + [v for v in _contested_values(store, t, "rounds") if isinstance(v, int)])
        if m.get("phase") == "swiss" and isinstance(rounds, int) and isinstance(rnd, int) and rnd > rounds:
            errs.append(f"{m['id']} : ronde {rnd} au-delà des {rounds} rondes annoncées")
        k = (m["tournament_id"], m.get("phase"), rnd)
        for side in ("entry_a", "entry_b"):
            eid = m.get(side)
            if eid is None:
                continue
            seen = per_round.setdefault(k, {})
            if eid in seen:
                errs.append(f"{m['id']} : participation {eid} déjà présente dans la ronde {rnd} "
                            f"({m.get('phase')}) avec {seen[eid]}")
            else:
                seen[eid] = m["id"]
    return errs


def warnings(store):
    """Avertissements sans échec : rondes manquantes dans un tournoi, par phase (S10)."""
    out = []
    rounds = {}
    for m in store.all("matches"):
        if m.get("status", "active") == "active" and isinstance(m.get("round"), int):
            rounds.setdefault((m["tournament_id"], m.get("phase")), set()).add(m["round"])
    for (tid, phase), rs in sorted(rounds.items()):
        missing = sorted(set(range(1, max(rs) + 1)) - rs)
        if missing:
            out.append(f"{tid} ({phase}) : rondes manquantes {missing}")
    return out
