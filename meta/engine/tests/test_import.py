import json
import os
import unittest

from meta.engine import cli
from meta.engine.importer import ImportError_, run_import
from meta.engine.pseudo import PseudoKeyMissing, pseudonym
from meta.engine.sources import SourceRefused
from meta.engine.store import Store
from meta.engine.tests.helpers import FIX, KEY, TmpMixin, doc


class SourcesTests(TmpMixin, unittest.TestCase):
    def test_source_non_verifiee_refusee(self):
        for sid in ("inkdecks", "ravensburger-playhub", "topdeck", "disneylorcana-recaps"):
            with self.assertRaises(SourceRefused):
                run_import(self.store, self.index, doc(source_id=sid, source_ref="https://x"))

    def test_source_inconnue_refusee(self):
        with self.assertRaises(SourceRefused):
            run_import(self.store, self.index, doc(source_id="nimporte"))

    def test_source_autorisee_sans_date_de_verification_refusee(self):
        self.store.get("sources", "test-api")["tos_checked_at"] = None
        with self.assertRaises(SourceRefused):
            run_import(self.store, self.index, doc(source_id="test-api", source_ref="https://x"))

    def test_source_externe_exige_l_adresse_d_origine(self):
        with self.assertRaises(ImportError_):
            run_import(self.store, self.index, doc(source_id="test-api"))

    def test_refus_n_ecrit_rien(self):
        before = self.db_text()
        try:
            run_import(self.store, self.index, doc(source_id="inkdecks", source_ref="https://x"))
        except SourceRefused:
            pass
        self.assertEqual(before, self.db_text())


class ImportTests(TmpMixin, unittest.TestCase):
    def test_import_complet(self):
        rep = run_import(self.store, self.index, doc(), now="2026-12-09")
        c = rep["counts"]
        self.assertEqual(rep["status"], "imported")
        self.assertEqual((c["tournaments_new"], c["entries_new"], c["matches_new"]), (1, 3, 4))
        self.assertEqual(c["decklists_new"], 2)  # Alice et Bob jouent la même liste : un seul enregistrement
        self.assertEqual(c["unresolved"], 1)
        es = self.store.all("entries")
        alice = next(e for e in es if e["rank"] == 1)
        chloe = next(e for e in es if e["rank"] == 3)
        self.assertTrue(alice["deck_complete"])
        self.assertFalse(chloe["deck_complete"])
        d = self.store.get("decklists", alice["decklist_id"])
        self.assertEqual(d["total"], 60)
        self.assertEqual(d["inks"], ["Amber", "Emerald"])
        u = self.store.all("unresolved")[0]
        self.assertEqual((u["line"], u["reason"], u["entry_id"]), ("2 Carte Qui N'Existe Pas", "carte inconnue", chloe["id"]))
        t = self.store.all("tournaments")[0]
        self.assertEqual(t["sources"][0], {"source_id": "ctk-manual", "source_ref": None,
                                            "collected_at": "2026-12-08", "import_run": rep["run_id"],
                                            "draws_distinguished": True})
        self.assertEqual(alice["record"], {"w": 4, "l": 0, "d": 0})

    def test_aucun_nom_de_joueur_stocke(self):
        run_import(self.store, self.index, doc())
        txt = self.db_text()
        for nm in ("Alice", "Martin", "Bob", "Chlo"):
            self.assertNotIn(nm, txt)
        self.assertIn(pseudonym("alice  MARTIN", KEY.encode()), txt)  # nom normalisé avant hachage

    def test_pseudonyme_depend_de_la_cle(self):
        self.assertNotEqual(pseudonym("Bob", b"k" * 16), pseudonym("Bob", b"j" * 16))
        self.assertEqual(pseudonym("Bob", b"k" * 16), pseudonym(" bob ", b"k" * 16))

    def test_cle_obligatoire(self):
        del os.environ["META_PSEUDO_KEY"]
        with self.assertRaises(PseudoKeyMissing):
            run_import(self.store, self.index, doc())

    def test_import_anonyme(self):
        del os.environ["META_PSEUDO_KEY"]
        rep = run_import(self.store, self.index, doc(matches=[]), anonymous=True)
        self.assertEqual(rep["counts"]["entries_new"], 3)
        self.assertTrue(all(e["player_id"] is None for e in self.store.all("entries")))

    def test_reimport_detecte(self):
        run_import(self.store, self.index, doc())
        before = self.db_text()
        rep = run_import(self.store, self.index, doc())
        self.assertEqual(rep["status"], "already_imported")
        self.assertEqual(before, self.db_text())

    def test_validation_du_fichier(self):
        for bad in (doc(schema="v0"), doc(collected_at=None), doc(tournament={"format": "standard"}),
                    doc(tournament={"date": "06/12/2026"}), doc(tournament={"players": -3})):
            with self.assertRaises(ImportError_):
                run_import(self.store, self.index, bad)

    def test_echec_partiel_n_ecrit_rien(self):
        before = self.db_text()
        bad = doc()
        bad["matches"].append({"round": 5, "a": "Bob", "b": "Alice Martin", "result": "victoire"})
        s2 = Store(self.store.root)
        with self.assertRaises(ValueError):
            run_import(s2, self.index, bad)
        self.assertEqual(before, self.db_text())  # s2 n'est jamais sauvegardé

    def test_conflits_journalises(self):
        run_import(self.store, self.index, doc())
        d2 = doc(collected_at="2026-12-09", entries=[{"player": "Bob", "rank": 3, "record": "3-1"}], matches=[])
        rep = run_import(self.store, self.index, d2)
        self.assertEqual(rep["counts"]["tournaments_merged"], 1)
        self.assertEqual(rep["counts"]["entries_merged"], 1)
        c = next(c for c in rep["conflicts"] if c["field"] == "entry.rank")
        self.assertEqual((c["kept"], c["incoming"]), (2, 3))
        bob = [e for e in self.store.all("entries") if e["rank"] == 2]
        self.assertEqual(len(bob), 1)
        self.assertEqual(len(bob[0]["sources"]), 2)


class CliTests(TmpMixin, unittest.TestCase):
    def test_dry_run_n_ecrit_rien(self):
        p = os.path.join(self.tmp, "t.json")
        with open(p, "w") as fh:
            json.dump(doc(), fh)
        self.store.save()
        before = self.db_text()
        rc = cli.main(["--db", self.store.root, "import", p, "--cards", os.path.join(FIX, "cards.json"), "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertEqual(before, self.db_text())
        rc = cli.main(["--db", self.store.root, "import", p, "--cards", os.path.join(FIX, "cards.json")])
        self.assertEqual(rc, 0)
        self.assertEqual(len(Store(self.store.root).all("tournaments")), 1)
        self.assertEqual(cli.main(["--db", self.store.root, "check", "--cards", os.path.join(FIX, "cards.json")]), 0)

    def test_source_refusee_code_retour(self):
        p = os.path.join(self.tmp, "t.json")
        with open(p, "w") as fh:
            json.dump(doc(source_id="inkdecks", source_ref="https://x"), fh)
        self.store.save()
        self.assertEqual(cli.main(["--db", self.store.root, "import", p, "--cards", os.path.join(FIX, "cards.json")]), 2)


if __name__ == "__main__":
    unittest.main()
