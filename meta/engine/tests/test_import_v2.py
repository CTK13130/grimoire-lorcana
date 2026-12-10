"""Étape 0 : format lme-import/2, nombre de manches (BO1 / BO3), conversion du format 1."""
import hashlib
import json
import os
import unittest

from meta.engine import cli
from meta.engine.importer import ImportError_, run_import
from meta.engine.integrity import check
from meta.engine.matches import MatchError
from meta.engine.merge import MergeError
from meta.engine.review import decide
from meta.engine.tests.helpers import FIX, FakeRealDb, TmpMixin, doc
from meta.engine.upgrade import UpgradeError, upgrade, upgrade_file

V1 = os.path.join(FIX, "import_v1.json")


def state(store):
    return json.dumps(store.t, sort_keys=True)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def struct(**kw):
    s = {"rounds": 6, "best_of": 3, "top_cut": 4}
    s.update(kw)
    return {k: v for k, v in s.items() if v is not None}


class FormatTests(TmpMixin, unittest.TestCase):
    def assertRefused(self, d, exc=ImportError_, contains=None):
        before = state(self.store)
        with self.assertRaises(exc) as cm:
            run_import(self.store, self.index, d)
        self.assertEqual(state(self.store), before)      # refus sans aucune écriture
        if contains:
            self.assertIn(contains, str(cm.exception))

    def test_format_1_refuse_avec_la_commande_de_conversion(self):
        with open(V1, encoding="utf-8") as f:
            self.assertRefused(json.load(f), contains="upgrade-import")

    def test_champs_obligatoires(self):
        for k in ("dataset", "draws_distinguished"):
            d = doc()
            del d[k]
            self.assertRefused(d, contains=k)
        self.assertRefused(doc(draws_distinguished="oui"), contains="draws_distinguished")
        d = doc()
        del d["tournament"]["structure"]
        self.assertRefused(d, contains="best_of")
        for bad in (None, 2, 5, True, "3"):
            self.assertRefused(doc(tournament={"structure": struct(best_of=bad)}), contains="best_of")
        self.assertRefused(doc(tournament={"structure": struct(best_of_top=2)}), contains="best_of_top")
        self.assertRefused(doc(tournament={"structure": struct(rounds=0)}), contains="rounds")

    def test_manches_selon_bo1_ou_bo3(self):
        bo1 = {"structure": struct(best_of=1)}
        self.assertRefused(doc(tournament=bo1, matches=[{"round": 1, "a": "Alice Martin", "b": "Bob",
                                                         "result": "win", "games": [2, 1]}]), exc=MatchError)
        self.assertRefused(doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob",
                                         "result": "win", "games": [3, 1]}]), exc=MatchError)
        rep = run_import(self.store, self.index, doc(tournament=bo1, matches=[
            {"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "games": [1, 0]}]))
        self.assertEqual(rep["status"], "imported")
        self.assertEqual(check(self.store, self.index), [])

    def test_bo3_deux_partout_impossible(self):
        for result, reason in (("draw", "played"), ("draw", "intentional")):
            self.assertRefused(doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": result,
                                             "reason": reason, "games": [2, 2]}]), exc=MatchError)
        self.assertRefused(doc(draws_distinguished=False, matches=[
            {"round": 1, "a": "Alice Martin", "b": "Bob", "result": "draw", "games": [2, 2, 1]}]), exc=MatchError)
        rep = run_import(self.store, self.index, doc(matches=[
            {"round": 1, "a": "Alice Martin", "b": "Bob", "result": "draw", "reason": "played", "games": [1, 1]},
            {"round": 2, "a": "Alice Martin", "b": "Chloé", "result": "win", "games": [1, 0]}]))
        self.assertEqual(rep["status"], "imported")
        m = next(x for x in self.store.all("matches") if x["winner"] == "draw")
        m["games"] = {"a": 2, "b": 2, "draws": 0}                  # forcé à la main
        self.assertTrue(any("2-2" in e or "deux manches gagnées" in e for e in check(self.store, self.index)))

    def test_best_of_top_pour_le_top_cut(self):
        st = {"structure": struct(best_of=1, best_of_top=3)}
        top = {"round": 1, "phase": "top", "a": "Alice Martin", "b": "Bob", "result": "win", "games": [2, 1]}
        swiss = dict(top, phase="swiss")
        self.assertRefused(doc(tournament=st, matches=[swiss]), exc=MatchError)
        rep = run_import(self.store, self.index, doc(tournament=st, matches=[top]))
        self.assertEqual(rep["status"], "imported")
        self.assertEqual(check(self.store, self.index), [])

    def test_bo1_et_bo3_validation_obligatoire(self):
        """P5, option A : jamais de fusion automatique ni de séparation silencieuse."""
        run_import(self.store, self.index, doc())
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10",
                                                     tournament={"structure": struct(best_of=1)}, matches=[]))
        self.assertIsNone(rep["merge_id"])
        self.assertIsNotNone(rep["review"])                                  # demande de validation créée
        self.assertEqual(rep["tournament_status"], "pending_review")        # exclu tant que non tranché
        self.assertTrue(any("BO3 / BO1" in x or "BO1 / BO3" in x for x in rep["review"]["candidates"][0]["reasons"]))
        before = state(self.store)
        with self.assertRaises(MergeError) as cm:
            decide(self.store, rep["review"]["id"], "merge", by="ctk")
        self.assertIn("Corriger le fichier", str(cm.exception))
        self.assertEqual(state(self.store), before)
        decide(self.store, rep["review"]["id"], "distinct", by="ctk", note="deux événements le même jour")
        self.assertEqual(len([t for t in self.store.all("tournaments") if t["status"] == "active"]), 2)

    def test_bo_different_avec_le_meme_identifiant(self):
        # même identifiant d'événement, mais nom et date sans rapport : seul l'identifiant rapproche
        run_import(self.store, self.index, doc(source_event_id="evt-42"))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[], source_event_id="evt-42",
                                                     tournament={"name": "Autre libellé", "date": "2026-12-01",
                                                                 "structure": struct(best_of=1)}))
        self.assertEqual(rep["review"]["level"], "uncertain")                # plus d'échec d'import
        self.assertTrue(any("même identifiant" in x for x in rep["review"]["candidates"][0]["reasons"]))
        self.assertEqual(rep["tournament_status"], "pending_review")

    def test_integrite_best_of_absent(self):
        run_import(self.store, self.index, doc())
        del self.store.all("tournaments")[0]["structure"]["best_of"]
        self.assertTrue(any("best_of" in e for e in check(self.store, self.index)))


class ConversionTests(TmpMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.v1_hash = sha(V1)
        with open(V1, encoding="utf-8") as f:
            self.v1 = json.load(f)

    def tearDown(self):
        self.assertEqual(sha(V1), self.v1_hash)          # l'original n'est jamais modifié
        super().tearDown()

    def test_conversion_sans_rien_deviner(self):
        out = os.path.join(self.tmp, "v2.json")
        new = upgrade_file(V1, out, dataset="test", best_of=3, draws="undistinguished")
        self.assertEqual(new["schema"], "lme-import/2")
        self.assertEqual(new["dataset"], "test")
        self.assertIs(new["draws_distinguished"], False)
        draw = next(m for m in new["matches"] if m["result"] == "draw")
        self.assertNotIn("reason", draw)
        rep = run_import(self.store, self.index, new)
        self.assertEqual(rep["status"], "imported")
        m = next(m for m in self.store.all("matches") if m["winner"] == "draw")
        self.assertEqual(m["outcome"], "draw_unspecified")
        self.assertEqual(check(self.store, self.index), [])

    def test_conversions_refusees(self):
        with self.assertRaises(UpgradeError):
            upgrade(self.v1, dataset="test", best_of=1, draws="undistinguished")       # contredit le fichier (BO3)
        with self.assertRaises(UpgradeError):
            upgrade(self.v1, dataset="test", best_of=3, draws="distinguished")         # nuls de type inconnu
        with self.assertRaises(UpgradeError):
            upgrade(self.v1, dataset="reference", best_of=3, draws="undistinguished")
        with self.assertRaises(UpgradeError):
            upgrade(dict(self.v1, schema="lme-import/2"), dataset="test", best_of=3, draws="undistinguished")
        no_draw = dict(self.v1, matches=[m for m in self.v1["matches"] if m["result"] != "draw"])
        self.assertIs(upgrade(no_draw, dataset="test", best_of=3, draws="distinguished")["draws_distinguished"], True)

    def test_sorties_refusees(self):
        with FakeRealDb(self.tmp) as fake:                  # dossier temporaire jouant le rôle de meta/db
            for target in (os.path.join(fake.path, "converti.json"),
                           os.path.join(fake.path, "sous", "converti.json")):
                with self.assertRaises(UpgradeError):
                    upgrade_file(V1, target, dataset="real", best_of=3, draws="undistinguished")
                self.assertFalse(os.path.exists(target))
            link = os.path.join(self.tmp, "lien-vers-db")
            os.symlink(fake.path, link)                     # contournement par lien symbolique
            with self.assertRaises(UpgradeError):
                upgrade_file(V1, os.path.join(link, "converti.json"), dataset="real", best_of=3, draws="undistinguished")
            self.assertFalse(os.path.exists(os.path.join(fake.path, "converti.json")))
        with self.assertRaises(UpgradeError):
            upgrade_file(V1, V1, dataset="test", best_of=3, draws="undistinguished")
        existing = os.path.join(self.tmp, "deja.json")
        with open(existing, "w") as f:
            f.write("{}")
        with self.assertRaises(UpgradeError):
            upgrade_file(V1, existing, dataset="test", best_of=3, draws="undistinguished")
        with open(existing) as f:
            self.assertEqual(f.read(), "{}")

    def test_champs_deja_presents(self):
        for k, good, bad in (("dataset", "test", "real"), ("draws_distinguished", False, True)):
            d = dict(self.v1, **{k: bad})
            with self.assertRaises(UpgradeError) as cm:
                upgrade(d, dataset="test", best_of=3, draws="undistinguished")
            self.assertIn(k, str(cm.exception))
            ok = upgrade(dict(self.v1, **{k: good}), dataset="test", best_of=3, draws="undistinguished")
            self.assertEqual(ok[k], good)

    def test_motifs_inconnus_du_format_1(self):
        for reason in ("penalty", "intentional", "PENALTY"):
            ms = [dict(self.v1["matches"][0], reason=reason)]
            with self.assertRaises(UpgradeError):
                upgrade(dict(self.v1, matches=ms), dataset="test", best_of=3, draws="undistinguished")
        ms = [dict(self.v1["matches"][0], result="loss", reason="Abandon")]
        self.assertEqual(upgrade(dict(self.v1, matches=ms), dataset="test", best_of=3,
                                 draws="undistinguished")["matches"][0]["reason"], "Abandon")

    def test_cli(self):
        out = os.path.join(self.tmp, "cli.json")
        args = ["upgrade-import", V1, "--out", out, "--dataset", "test", "--best-of", "3"]
        self.assertEqual(cli.main(args + ["--draws", "distinguished"]), 2)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(cli.main(args + ["--draws", "undistinguished"]), 0)
        self.assertTrue(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
