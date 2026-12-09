"""Contrôle d'intégrité de meta/db/ (références, statuts, doublons, sources, identités).

check(store, index=None) -> liste d'erreurs (vide si tout est cohérent).
Avec un index de cartes, vérifie aussi que chaque carte des decklists existe dans la base.
"""
from . import identities
from .identities import PID
from .sources import validate_source


def check(store, index=None):
    errs = []
    T = store.t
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
        for d in store.all("decklists"):
            for c in d["cards"]:
                if c["card_id"] not in index.by_id:
                    errs.append(f"{d['id']} : carte {c['card_id']} absente de la base")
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
