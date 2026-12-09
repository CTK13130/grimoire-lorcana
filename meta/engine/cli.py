"""Ligne de commande du Lorcana Meta Engine.

  python3 -m meta.engine.cli import FICHIER.json --cards www/data/cards.json [--en en.json] [--dry-run] [--anonymous]
  python3 -m meta.engine.cli reviews
  python3 -m meta.engine.cli decide REVIEW_ID merge|distinct --by NOM [--target TOURNOI] [--note TEXTE]
  python3 -m meta.engine.cli check --cards www/data/cards.json

Options communes : --db meta/db (dossier des données brutes)
"""
import argparse
import json
import sys

from .cards import CardIndex
from .importer import ImportError_, run_import
from .pseudo import PseudoKeyMissing
from .review import ReviewError, decide, pending
from .sources import SourceRefused, validate_source
from .store import Store


def check(store, index):
    """Contrôle d'intégrité de meta/db/ (références, cartes, sources)."""
    errs = []
    for s in store.all("sources"):
        errs += validate_source(s)
    T = store.t
    for e in store.all("entries"):
        if e["tournament_id"] not in T["tournaments"]:
            errs.append(f"{e['id']} : tournoi inconnu")
        if e.get("decklist_id") and e["decklist_id"] not in T["decklists"]:
            errs.append(f"{e['id']} : decklist inconnue")
    for d in store.all("decklists"):
        for c in d["cards"]:
            if c["card_id"] not in index.by_id:
                errs.append(f"{d['id']} : carte {c['card_id']} absente de la base")
    for m in store.all("matches"):
        for k in ("entry_a", "entry_b"):
            if m.get(k) and m[k] not in T["entries"]:
                errs.append(f"{m['id']} : {k} inconnu")
    for t in store.all("tournaments"):
        for p in t["sources"]:
            if p["source_id"] not in T["sources"]:
                errs.append(f"{t['id']} : source inconnue {p['source_id']}")
        if t.get("status") == "merged" and t.get("merged_into") not in T["tournaments"]:
            errs.append(f"{t['id']} : fusionné dans un tournoi inconnu")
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
    for r in store.all("reviews"):
        if r["tournament_id"] not in T["tournaments"]:
            errs.append(f"{r['id']} : tournoi inconnu")
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser(prog="meta.engine")
    ap.add_argument("--db", default="meta/db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("import")
    pi.add_argument("file")
    pi.add_argument("--cards", required=True)
    pi.add_argument("--en")
    pi.add_argument("--dry-run", action="store_true")
    pi.add_argument("--anonymous", action="store_true")
    sub.add_parser("reviews")
    pd = sub.add_parser("decide")
    pd.add_argument("review_id")
    pd.add_argument("decision", choices=["merge", "distinct"])
    pd.add_argument("--by", required=True)
    pd.add_argument("--target")
    pd.add_argument("--note")
    pc = sub.add_parser("check")
    pc.add_argument("--cards", required=True)
    a = ap.parse_args(argv)
    store = Store(a.db)
    try:
        if a.cmd == "import":
            index = CardIndex.load(a.cards, a.en)
            with open(a.file, encoding="utf-8") as f:
                doc = json.load(f)
            rep = run_import(store, index, doc, file_name=a.file, anonymous=a.anonymous)
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            if not a.dry_run and rep["status"] == "imported":
                store.save()
        elif a.cmd == "reviews":
            print(json.dumps(pending(store), ensure_ascii=False, indent=2))
        elif a.cmd == "decide":
            print(json.dumps(decide(store, a.review_id, a.decision, by=a.by, target=a.target, note=a.note), ensure_ascii=False, indent=2))
            store.save()
        elif a.cmd == "check":
            errs = check(store, CardIndex.load(a.cards))
            print("\n".join(errs) or "OK")
            return 1 if errs else 0
    except (ImportError_, SourceRefused, PseudoKeyMissing, ReviewError, ValueError) as e:
        print("ERREUR :", e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
