"""Étape 0 : cohérence des rondes (S10). Une opération qui créerait une erreur de rondes est
refusée et entièrement annulée (P1) ; des rondes manquantes ne sont qu'un avertissement."""
import io
import json
import os
import unittest
from contextlib import redirect_stdout

from meta.engine import cli
from meta.engine.importer import ImportError_, run_import
from meta.engine.integrity import check, warnings
from meta.engine.merge import MergeError
from meta.engine.review import decide
from meta.engine.tests.helpers import DECK_FR, FIX, TmpMixin, doc

A, B, C = "Alice Martin", "Bob", "Chloé"


def m(rnd, a, b, phase="swiss"):
    return {"round": rnd, "phase": phase, "a": a, "b": b, "result": "win"}


def state(store):
    return json.dumps(store.t, sort_keys=True)


def files_of(root):
    out = {}
    for f in sorted(os.listdir(root)):
        with open(os.path.join(root, f), encoding="utf-8") as fh:
            out[f] = fh.read()
    return out


class RondesTests(TmpMixin, unittest.TestCase):
    def assertImportRefused(self, d, contains):
        before = state(self.store)
        with self.assertRaises(ImportError_) as cm:
            run_import(self.store, self.index, d)
        self.assertIn(contains, str(cm.exception))
        self.assertEqual(state(self.store), before)              # rien de partiellement importé

    def test_participation_deux_fois_dans_une_ronde(self):
        self.assertImportRefused(doc(matches=[m(1, A, B), m(1, A, C)]), "déjà présente dans la ronde 1")

    def test_ronde_au_dela_du_nombre_annonce(self):
        self.assertImportRefused(doc(matches=[m(7, A, B)]), "ronde 7 au-delà des 6")       # 6 rondes annoncées

    def test_import_refuse_rien_n_est_ecrit_sur_disque(self):
        run_import(self.store, self.index, doc())
        self.store.save()
        files = files_of(self.store.root)
        path = os.path.join(self.tmp, "refus.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc(collected_at="2026-12-10", tournament={"name": "Autre tournoi", "date": "2026-12-20"},
                          matches=[m(1, A, B), m(1, A, C)]), f)
        self.assertEqual(cli.main(["--db", self.store.root, "import", path, "--cards", f"{FIX}/cards.json"]), 2)
        self.assertEqual(files_of(self.store.root), files)

    def test_fusion_refusee_si_elle_cree_une_double_participation(self):
        run_import(self.store, self.index, doc(matches=[m(1, A, B)]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament={"date": "2026-12-09"},
                                                     matches=[m(1, A, C)]))
        self.assertEqual(rep["tournament_status"], "pending_review")
        before = state(self.store)
        with self.assertRaises(MergeError) as cm:
            decide(self.store, rep["review"]["id"], "merge", by="ctk")
        self.assertIn("déjà présente dans la ronde 1", str(cm.exception))
        self.assertEqual(state(self.store), before)              # fusion entièrement annulée
        self.assertEqual(check(self.store, self.index), [])

    def test_reunion_de_participations_refusee_si_double_participation(self):
        run_import(self.store, self.index, doc(matches=[m(1, A, B)]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", entries=[
            {"player": "Alicia M", "rank": 1, "deck": DECK_FR}, {"player": C, "rank": 3}],
            matches=[m(1, "Alicia M", C)]))
        rv = next(r for r in self.store.all("reviews") if r["kind"] == "entry")
        self.assertEqual(rep["counts"]["possible_duplicates"], 1)
        before = state(self.store)
        with self.assertRaises(MergeError) as cm:
            decide(self.store, rv["id"], "same", by="ctk")      # même joueur => deux matchs en ronde 1
        self.assertIn("déjà présente dans la ronde 1", str(cm.exception))
        self.assertEqual(state(self.store), before)
        self.assertEqual(check(self.store, self.index), [])

    def test_rondes_manquantes_simple_avertissement(self):
        run_import(self.store, self.index, doc(matches=[m(1, A, B), m(3, A, C)]))
        self.assertEqual(check(self.store, self.index), [])
        w = warnings(self.store)
        self.assertEqual(len(w), 1)
        self.assertIn("rondes manquantes [2]", w[0])
        self.store.save()
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli.main(["--db", self.store.root, "check", "--cards", f"{FIX}/cards.json"]), 0)
        self.assertIn("AVERTISSEMENT", buf.getvalue())

    def test_suisse_et_top_cut_independants(self):
        run_import(self.store, self.index, doc(matches=[m(1, A, B), m(1, A, C, phase="top")]))
        self.assertEqual(check(self.store, self.index), [])
        self.assertEqual(warnings(self.store), [])


if __name__ == "__main__":
    unittest.main()
