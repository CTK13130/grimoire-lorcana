"""Étape 1, palier C, tâches C3 et C4 : commandes stats et report, contrôles préalables, jeu de
démonstration. Dossiers temporaires fictifs seulement ; la commande n'est jamais lancée sur le
vrai meta/db."""
import contextlib
import io
import json
import os
import subprocess
import unittest

from meta.engine import cli
from meta.engine.store import Store
from meta.engine.stats import fingerprints as F
from meta.engine.stats import output as O
from meta.engine.stats import reader as RD
from meta.engine.tests import demo
from meta.engine.tests import helpers as H
from meta.engine.tests.test_sorties import Base

CARDS = os.path.join(H.FIX, "cards.json")


class CommandeTests(Base):
    def run_cli(self, *args, db=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["--db", db or self.root, *args])
        return rc, out.getvalue(), err.getvalue()

    def stats(self, *extra, db=None, ds="test", out=None):
        return self.run_cli("stats", "--dataset", ds, "--cards", CARDS, "--out", out or self.out, *extra, db=db)

    def test_stats_ecrit_la_paire(self):
        rc, out, err = self.stats()
        self.assertEqual(rc, 0, err)
        res = json.loads(out)
        self.assertEqual(sorted(res["fichiers"]), ["meta-stats-expert.test.json", "meta-stats.test.json"])
        self.assertEqual(RD.verify_publication(self.out, "test"), [])
        self.assertEqual(self.read("meta-stats.test.json")["indicateurs"], [])      # aucun indicateur de module
        self.assertEqual(self.read("meta-stats-expert.test.json")["indicateurs"], [])

    def test_deux_executions_identiques(self):
        self.assertEqual(self.stats()[0], 0)
        a = {f: F.file_sha256(os.path.join(self.out, f)) for f in os.listdir(self.out)}
        self.assertEqual(self.stats("--remplacer")[0], 0)
        b = {f: F.file_sha256(os.path.join(self.out, f)) for f in os.listdir(self.out)}
        self.assertEqual(a, b)

    def test_refus_prealables_rien_ecrit(self):
        cases = []
        nomark = os.path.join(self.tmp, "sans-marqueur")
        os.makedirs(nomark)
        cases.append(({"db": nomark}, "B1"))
        cases.append(({"ds": "real"}, "B1"))                                    # dossier test demandé comme real
        cases.append(({"ds": "simulation"}, "B1"))
        cases.append(({"ds": "reference"}, "reference"))
        cases.append(({"out": os.path.join(O.REPO_ROOT, "www")}, "www/"))
        cases.append(({"out": os.path.join(O.REPO_ROOT, "meta", "db")}, "meta/db"))
        cases.append(({"out": os.path.join(O.REPO_ROOT, "tmp-sortie")}, "dépôt"))
        for kw, word in cases:
            rc, _, err = self.stats(**kw)
            self.assertEqual(rc, 2, kw)
            self.assertIn(word, err, kw)
            self.assertFalse(os.path.exists(self.out) and os.listdir(self.out), kw)
        self.assertFalse(os.path.exists(os.path.join(O.REPO_ROOT, "tmp-sortie")))

    def test_integrite_en_defaut(self):
        p = os.path.join(self.root, "entries.jsonl")
        with open(p, encoding="utf-8") as f:
            lines = [json.loads(x) for x in f if x.strip()]
        lines[0]["tournament_id"] = "t_inexistant"
        with open(p, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in lines)
        rc, _, err = self.stats()
        self.assertEqual(rc, 2)
        self.assertIn("intégrité", err)

    def test_table_des_periodes_invalide(self):
        p = os.path.join(self.root, "periods.jsonl")
        with open(p, encoding="utf-8") as f:
            lines = [json.loads(x) for x in f if x.strip()]
        lines[0]["format"] = "vintage"
        with open(p, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in lines)
        rc, _, err = self.stats()
        self.assertEqual(rc, 2)
        self.assertTrue("période" in err or "periode" in err, err)

    def test_fichiers_existants(self):
        self.assertEqual(self.stats()[0], 0)
        rc, _, err = self.stats()
        self.assertEqual(rc, 2)
        self.assertIn("remplacement non demandé", err)

    def test_report(self):
        self.assertEqual(self.stats()[0], 0)
        rc, out, err = self.run_cli("report", "--dataset", "test", "--out", self.out)
        self.assertEqual(rc, 0, err)
        path = out.strip()
        self.assertTrue(path.startswith(self.out) and path.endswith("rapport-meta-stats.test.html"))
        rc, _, err = self.run_cli("report", "--dataset", "test", "--out", self.out,
                                  "--html", os.path.join(O.REPO_ROOT, "www", "rapport.html"))
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(os.path.join(O.REPO_ROOT, "www", "rapport.html")))

    def test_b5_plante_commande(self):
        from unittest import mock
        with mock.patch.object(O, "_b5_relecture", side_effect=RuntimeError("relecture impossible")):
            rc, _, err = self.stats()
        self.assertEqual(rc, 2)
        self.assertIn("publication non valide", err)
        self.assertTrue(RD.verify_publication(self.out, "test"))
        with self.assertRaises(RD.ReadRefused):
            RD.lire("coach", os.path.join(self.out, "meta-stats.test.json"), dataset="test")

    def test_faux_meta_db_real(self):
        fake = self.fake_real()
        rc, _, err = self.stats(db=fake, ds="real")
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(os.listdir(self.out)), ["meta-stats-expert.json", "meta-stats.json"])
        self.assertEqual(self.read("meta-stats.json")["jeu"], "real")


class DemonstrationTests(Base):
    def test_chaque_exclusion_prevue_avec_son_motif(self):
        self.write()
        exp = self.read("meta-stats-expert.test.json")
        got = demo.cases(Store(self.root))
        for case in demo.EXPECTED:
            self.assertGreater(got[case], 0, case)
        self.assertEqual(got["autre"], 0)                                   # aucun enregistrement non expliqué
        for case, (unit, _, reasons) in demo.EXPECTED.items():                # chaque motif présent dans le fichier
            for r in reasons:
                self.assertGreater(sum(f[unit].get(r, 0) for f in exp["exclusions"].values()), 0, (case, r))
        self.assertEqual({f: d["motif"] for f, d in exp["formats_refuses"].items()}, demo.EXPECTED_REFUSED_FORMATS)
        self.assertEqual(exp["exclusions"]["infinity"]["entries"].get("no_period"), 2)

    def test_demande_en_attente_distincte_de_la_fusion(self):
        s = Store(self.root)
        statuses = {t["id"]: t["status"] for t in s.all("tournaments")}
        pending = [e for e in s.all("entries") if statuses[e["tournament_id"]] == "pending_review"]
        merged = [e for e in s.all("entries") if e.get("status") == "merged"]
        self.assertGreater(len(pending), 0)                                 # vraies participations en attente
        self.assertGreater(len(merged), 0)
        got = demo.cases(s)
        self.assertEqual(got["demande en attente"], len(pending))
        self.assertEqual(got["absorbé par une fusion"], len(merged))

    def test_enregistrements_et_motifs_comptes_separement(self):
        self.write()
        exp = self.read("meta-stats-expert.test.json")
        pop = exp["population"]
        recs = exp["enregistrements_exclus"]
        self.assertEqual(sum(f["entries"] for f in recs.values()), pop["entries_total"] - pop["entries_counted"])
        self.assertEqual(sum(f["matches"] for f in recs.values()), pop["matches_total"] - pop["matches_counted"])
        motifs = sum(sum(f["entries"].values()) for f in exp["exclusions"].values())
        self.assertGreater(motifs, sum(f["entries"] for f in recs.values()))  # plusieurs motifs par enregistrement
        self.assertEqual(motifs, sum(pop["entries_excluded_by_reason"].values()))
        self.assertEqual(sum(f["lists"] for f in recs.values()), sum(pop["decks_excluded_by_reason"].values()))

    def test_dimensions_de_la_demonstration(self):
        self.write()
        scopes = [p["scope"] for p in self.read("meta-stats-expert.test.json")["perimetres"]]
        self.assertEqual({s["format"] for s in scopes}, {"core", "infinity"})
        self.assertEqual({s["best_of"] for s in scopes}, {1, 3})
        self.assertEqual({s["phase"] for s in scopes}, {None, "swiss", "top"})
        anon = sum(p["sans_pseudonyme"] for p in self.read("meta-stats-expert.test.json")["perimetres"])
        self.assertEqual(anon, 2)

    def test_demonstration_reproductible(self):
        other = os.path.join(self.tmp, "db2")
        demo.build(other, "test", self.index)
        self.assertEqual(F.db_fingerprint(other), F.db_fingerprint(self.root))


class DepotTests(unittest.TestCase):
    def test_aucun_fichier_statistique_suivi_par_git(self):
        r = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=O.REPO_ROOT,
                           capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("dépôt git indisponible")
        names = [os.path.basename(f) for f in r.stdout.split()]
        self.assertEqual([n for n in names if n.startswith("meta-stats") and n.endswith(".json")], [])
        self.assertEqual([n for n in names if n.startswith("rapport-meta-stats")], [])


if __name__ == "__main__":
    unittest.main()
