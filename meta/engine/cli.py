"""Ligne de commande du Lorcana Meta Engine.

  python3 -m meta.engine.cli import FICHIER.json --cards www/data/cards.json [--en en.json] [--dry-run] [--anonymous]
  python3 -m meta.engine.cli reviews
  python3 -m meta.engine.cli decide REVIEW_ID merge|same|distinct --by NOM [--target ID] [--note TEXTE]
  python3 -m meta.engine.cli merges                      # fusions appliquées / annulées
  python3 -m meta.engine.cli unmerge MERGE_ID --by NOM --reason TEXTE
  python3 -m meta.engine.cli pseudo "Nom du joueur"      # affiche le pseudonyme (rien n'est écrit)
  python3 -m meta.engine.cli link P_A P_B --by NOM [--note TEXTE]
  python3 -m meta.engine.cli unlink LINK_ID --by NOM --reason TEXTE
  python3 -m meta.engine.cli disputes [--all]           # contestations ouvertes (ou toutes)
  python3 -m meta.engine.cli resolve DISPUTE_ID keep|incoming|value --by NOM [--value JSON] [--note TEXTE]
  python3 -m meta.engine.cli population                  # effectifs comptables et motifs d'exclusion
  python3 -m meta.engine.cli divergences --cards www/data/cards.json
  python3 -m meta.engine.cli check --cards www/data/cards.json

Options communes : --db meta/db (dossier des données brutes)
"""
import argparse
import json
import sys

from . import identities
from .cards import CardIndex
from .identities import IdentityError
from .importer import ImportError_, run_import
from .cards import divergences
from .disputes import DisputeError
from .disputes import resolve as resolve_dispute
from .integrity import check  # noqa: F401 (réexporté)
from .population import population, summary
from .merge import MergeError, UnmergeRefused, unmerge
from .pseudo import PseudoKeyMissing, get_key, pseudonym
from .review import ReviewError, decide, pending
from .sources import SourceRefused
from .store import Store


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
    pd.add_argument("decision", choices=["merge", "same", "distinct"])
    pd.add_argument("--by", required=True)
    pd.add_argument("--target")
    pd.add_argument("--note")
    sub.add_parser("merges")
    pu = sub.add_parser("unmerge")
    pu.add_argument("merge_id")
    pu.add_argument("--by", required=True)
    pu.add_argument("--reason", required=True)
    pp = sub.add_parser("pseudo")
    pp.add_argument("name")
    pl = sub.add_parser("link")
    pl.add_argument("a")
    pl.add_argument("b")
    pl.add_argument("--by", required=True)
    pl.add_argument("--note")
    pn = sub.add_parser("unlink")
    pn.add_argument("link_id")
    pn.add_argument("--by", required=True)
    pn.add_argument("--reason", required=True)
    pdi = sub.add_parser("disputes")
    pdi.add_argument("--all", action="store_true")
    pr = sub.add_parser("resolve")
    pr.add_argument("dispute_id")
    pr.add_argument("decision", choices=["keep", "incoming", "value"])
    pr.add_argument("--by", required=True)
    pr.add_argument("--value")
    pr.add_argument("--note")
    sub.add_parser("population")
    pv = sub.add_parser("divergences")
    pv.add_argument("--cards", required=True)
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
        elif a.cmd == "merges":
            print(json.dumps([{k: g.get(k) for k in ("id", "kind", "status", "level", "target", "merged", "at", "by",
                                                     "to_confirm", "undone_at")} for g in store.all("merges")],
                             ensure_ascii=False, indent=2))
        elif a.cmd == "unmerge":
            g = unmerge(store, a.merge_id, by=a.by, reason=a.reason, integrity=check)
            print(json.dumps({"undone": g["id"], "status": g["status"]}, ensure_ascii=False))
            store.save()
        elif a.cmd == "pseudo":
            print(pseudonym(a.name, get_key()))
        elif a.cmd == "link":
            with store.transaction():
                print(json.dumps(identities.link(store, a.a, a.b, by=a.by, note=a.note), ensure_ascii=False, indent=2))
                errs = check(store)
                if errs:
                    raise IdentityError("; ".join(errs))
            store.save()
        elif a.cmd == "unlink":
            with store.transaction():
                print(json.dumps(identities.revoke(store, a.link_id, by=a.by, reason=a.reason), ensure_ascii=False, indent=2))
                errs = check(store)
                if errs:
                    raise IdentityError("; ".join(errs))
            store.save()
        elif a.cmd == "disputes":
            ds = [d for d in store.all("disputes") if a.all or d["status"] == "open"]
            print(json.dumps(ds, ensure_ascii=False, indent=2))
        elif a.cmd == "resolve":
            value = json.loads(a.value) if a.value is not None else None
            print(json.dumps(resolve_dispute(store, a.dispute_id, a.decision, by=a.by, note=a.note, value=value),
                             ensure_ascii=False, indent=2))
            store.save()
        elif a.cmd == "population":
            print(json.dumps(summary(population(store)), ensure_ascii=False, indent=2))
        elif a.cmd == "divergences":
            dv = divergences(store, CardIndex.load(a.cards))
            print(json.dumps(dv, ensure_ascii=False, indent=2))
            return 1 if any(d["kind"] in ("missing", "remapped") for d in dv) else 0
        elif a.cmd == "check":
            errs = check(store, CardIndex.load(a.cards))
            print("\n".join(errs) or "OK")
            return 1 if errs else 0
    except (ImportError_, SourceRefused, PseudoKeyMissing, ReviewError, MergeError, UnmergeRefused,
            IdentityError, DisputeError, ValueError) as e:
        print("ERREUR :", e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
