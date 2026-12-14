"""Ligne de commande du Lorcana Meta Engine.

  python3 -m meta.engine.cli import FICHIER.json --cards www/data/cards.json [--en en.json] [--dry-run] [--anonymous]
  python3 -m meta.engine.cli reviews
  python3 -m meta.engine.cli decide REVIEW_ID merge|same|distinct|reject --by NOM [--target ID] [--note TEXTE]
        (reject : demande de tournoi seulement, --note = motif obligatoire)
  python3 -m meta.engine.cli reject TOURNAMENT_ID --by NOM --reason TEXTE   # import erroné, définitif
  python3 -m meta.engine.cli merges                      # fusions appliquées / annulées
  python3 -m meta.engine.cli unmerge MERGE_ID --by NOM --reason TEXTE
  python3 -m meta.engine.cli pseudo "Nom du joueur"      # affiche le pseudonyme (rien n'est écrit)
  python3 -m meta.engine.cli link P_A P_B --by NOM [--note TEXTE]
  python3 -m meta.engine.cli unlink LINK_ID --by NOM --reason TEXTE
  python3 -m meta.engine.cli disputes [--all]           # contestations ouvertes (ou toutes)
  python3 -m meta.engine.cli resolve DISPUTE_ID keep|incoming|value --by NOM [--value JSON] [--note TEXTE]
  python3 -m meta.engine.cli population --dataset real    # effectifs comptables et motifs d'exclusion
  python3 -m meta.engine.cli periods                     # périodes de méta et tournois par période
  python3 -m meta.engine.cli upgrade-import ANCIEN.json --out NOUVEAU.json --dataset real|test|simulation \
        --best-of 1|3 [--best-of-top 1|3] --draws distinguished|undistinguished   # format 1 -> format 2
  python3 -m meta.engine.cli init-db DOSSIER --dataset test|simulation   # dossier de données hors meta/db
  python3 -m meta.engine.cli divergences --cards www/data/cards.json
  python3 -m meta.engine.cli check --cards www/data/cards.json
  python3 -m meta.engine.cli version                     # numéro, canal et empreinte du code du moteur
  python3 -m meta.engine.cli stats --dataset real|test|simulation --cards CARTES.json --out DOSSIER [--remplacer]
        # écrit meta-stats.json et meta-stats-expert.json (suffixés hors real) hors du dépôt ; étape 1 : aucun
        # indicateur de module, listes d'indicateurs vides ; reference refusé
  python3 -m meta.engine.cli report --dataset real|test|simulation --out DOSSIER [--html FICHIER]
        # rapport HTML autonome construit à partir des deux fichiers seulement

Options communes : --db meta/db (dossier des données brutes)
"""
import argparse
import json
import os
import shutil
import sys

from . import identities
from .cards import CardIndex
from .identities import IdentityError
from .importer import ImportError_, run_import
from .cards import divergences
from .disputes import DisputeError
from .disputes import resolve as resolve_dispute
from .integrity import check  # noqa: F401 (réexporté)
from .integrity import warnings as integrity_warnings
from . import periods as P
from .dataset import DatasetError, inside_real_db, write_marker
from .upgrade import UpgradeError, upgrade_file
from .version import info as version_info
from .population import population, summary
from .merge import MergeError, UnmergeRefused, unmerge
from .pseudo import PseudoKeyMissing, get_key, pseudonym
from .review import ReviewError, decide, pending, reject_tournament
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
    pd.add_argument("decision", choices=["merge", "same", "distinct", "reject"])
    pd.add_argument("--by", required=True)
    pd.add_argument("--target")
    pd.add_argument("--note")
    prj = sub.add_parser("reject")
    prj.add_argument("tournament_id")
    prj.add_argument("--by", required=True)
    prj.add_argument("--reason", required=True)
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
    ppo = sub.add_parser("population")
    ppo.add_argument("--dataset", required=True, choices=["real", "test", "simulation"])
    sub.add_parser("periods")
    pug = sub.add_parser("upgrade-import")
    pug.add_argument("file")
    pug.add_argument("--out", required=True)
    pug.add_argument("--dataset", required=True, choices=["real", "test", "simulation"])
    pug.add_argument("--best-of", required=True, type=int, choices=[1, 3])
    pug.add_argument("--best-of-top", type=int, choices=[1, 3])
    pug.add_argument("--draws", required=True, choices=["distinguished", "undistinguished"])
    pin = sub.add_parser("init-db")
    pin.add_argument("path")
    pin.add_argument("--dataset", required=True, choices=["test", "simulation"])
    pv = sub.add_parser("divergences")
    pv.add_argument("--cards", required=True)
    pc = sub.add_parser("check")
    pc.add_argument("--cards", required=True)
    sub.add_parser("version")
    pst = sub.add_parser("stats")
    pst.add_argument("--dataset", required=True, choices=["real", "test", "simulation", "reference"])
    pst.add_argument("--cards", required=True)
    pst.add_argument("--en")
    pst.add_argument("--out", required=True)
    pst.add_argument("--remplacer", action="store_true")
    prp = sub.add_parser("report")
    prp.add_argument("--dataset", required=True, choices=["real", "test", "simulation"])
    prp.add_argument("--out", required=True)
    prp.add_argument("--html")
    a = ap.parse_args(argv)
    if a.cmd == "version":                 # n'ouvre aucun dossier de données
        print(json.dumps(version_info(), ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if a.cmd in ("stats", "report"):       # le dossier de données est lu par l'écrivain, jamais modifié
        return _stats_commands(a)
    try:
        if a.cmd == "upgrade-import":   # n'ouvre aucun dossier de données
            upgrade_file(a.file, a.out, dataset=a.dataset, best_of=a.best_of, best_of_top=a.best_of_top, draws=a.draws)
            print(f"converti : {a.out}")
            return 0
        if a.cmd == "init-db":
            if inside_real_db(a.path):
                raise DatasetError("init-db refusé dans meta/db")
            if os.path.exists(a.path) and os.listdir(a.path):
                raise DatasetError(f"{a.path} n'est pas vide")
            write_marker(a.path, a.dataset)
            shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "db", "sources.jsonl"), a.path)
            print(f"dossier « {a.dataset} » créé : {a.path} (registre des sources copié)")
            return 0
    except (DatasetError, UpgradeError, OSError, ValueError) as e:
        print("ERREUR :", e, file=sys.stderr)
        return 2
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
        elif a.cmd == "reject":
            t = reject_tournament(store, a.tournament_id, by=a.by, reason=a.reason)
            print(json.dumps({"rejected": t["id"], "status": t["status"], "rejection": t["rejection"]},
                             ensure_ascii=False, indent=2))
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
            print(json.dumps(summary(population(store, dataset=a.dataset)), ensure_ascii=False, indent=2))
        elif a.cmd == "periods":
            tbl = P.table(store)
            asg = P.assignments(store)
            counts = {}
            for pid, why in asg.values():
                k = pid or f"(aucune : {why})"
                counts[k] = counts.get(k, 0) + 1
            print(json.dumps({"periods": {f: [{k: p[k] for k in ("id", "start", "kind", "label", "source_url")}
                                              for p in v["periods"]] for f, v in tbl.items()},
                              "verified_until": {f: v["verified_until"] for f, v in tbl.items()},
                              "tournaments_by_period": counts}, ensure_ascii=False, indent=2))
        elif a.cmd == "divergences":
            dv = divergences(store, CardIndex.load(a.cards))
            print(json.dumps(dv, ensure_ascii=False, indent=2))
            return 1 if any(d["kind"] in ("missing", "remapped") for d in dv) else 0
        elif a.cmd == "check":
            errs = check(store, CardIndex.load(a.cards))
            print("\n".join(errs) or "OK")
            for w in integrity_warnings(store):
                print("AVERTISSEMENT :", w)
            return 1 if errs else 0
    except (ImportError_, SourceRefused, PseudoKeyMissing, ReviewError, MergeError, UnmergeRefused,
            IdentityError, DisputeError, ValueError) as e:
        print("ERREUR :", e, file=sys.stderr)
        return 2
    return 0


def _stats_commands(a):
    """Commandes stats et report (étape 1, palier C) : 0 écrit, 2 refusé (rien n'est écrit)."""
    from .stats import output as O
    from .stats import report as RP
    try:
        if a.cmd == "stats":
            if a.dataset == "reference":
                raise O.OutputRefused(["jeu « reference » : jamais calculé à l'étape 1 (listes lues au calcul à "
                                       "partir de l'étape 4)"])
            index = CardIndex.load(a.cards, a.en)
            res = O.write(a.db, index, a.out, a.dataset, (), replace=a.remplacer)
            print(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        html_path = a.html or os.path.join(a.out, f"rapport-{O.file_names(a.dataset)['public'][:-5]}.html")
        why = O.out_dir_problem(os.path.dirname(os.path.abspath(html_path)))
        if why:
            raise O.OutputRefused([why.replace("dossier de sortie", "rapport")])
        text = RP.render(a.out, a.dataset)
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(text)
        print(html_path)
        return 0
    except (O.OutputRefused, OSError, ValueError) as e:
        print("ERREUR :", e, file=sys.stderr)
        return 2
    except Exception as e:              # contrôle impossible (ex. relecture B5 en échec) : jamais publié
        print(f"ERREUR interne ({type(e).__name__}) : {e} — publication non valide ; une écriture "
              "interrompue laisse son journal et sera reprise ou annulée à l'écriture suivante", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
