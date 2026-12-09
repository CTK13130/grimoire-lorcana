"""Étape 0 : séparation des jeux de données (real / test / reference / simulation).

Tous les dossiers utilisés ici sont temporaires. Les règles propres à meta/db sont vérifiées sur
un dossier temporaire qui en joue le rôle (FakeRealDb : dataset.DB_DIR et dataset.REAL_DB
redirigés) ; aucun test de refus ne vise le vrai meta/db, qui n'est que lu. Chaque test vérifie
en plus que le vrai meta/db est identique avant et après lui.
"""
import json
import os
import shutil
import tempfile
import unittest

from meta.engine import cli
from meta.engine import dataset as D
from meta.engine.dedup import match_level
from meta.engine.importer import ImportError_, run_import
from meta.engine.integrity import check
from meta.engine.merge import MergeError, merge_tournaments
from meta.engine.population import population
from meta.engine.store import Store
from meta.engine.tests.helpers import KEY, REAL_DB_DIR, FakeRealDb, TmpMixin, card_index, doc, real_db_fingerprint


def state(store):
    return json.dumps(store.t, sort_keys=True)


class RealDbIntactMixin:
    def setUp(self):
        self._real_before = real_db_fingerprint()
        super().setUp()

    def tearDown(self):
        super().tearDown()
        self.assertEqual(real_db_fingerprint(), self._real_before, "le vrai meta/db a été modifié")


class VraiMetaDbTests(unittest.TestCase):
    """Lecture seule du vrai meta/db."""
    def test_vrai_meta_db_declare_real(self):
        self.assertEqual(D.read_marker(REAL_DB_DIR), ("real", None))
        self.assertTrue(D.is_real_db(REAL_DB_DIR))
        self.assertFalse(os.path.islink(REAL_DB_DIR))
        self.assertEqual(D.check_store(Store(REAL_DB_DIR)), [])


class MarqueurTests(RealDbIntactMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().tearDown()

    def test_ecriture_du_marqueur(self):
        d = os.path.join(self.tmp, "t")
        D.write_marker(d, "test")
        self.assertEqual(D.read_marker(d), ("test", None))
        with self.assertRaises(D.DatasetError):
            D.write_marker(d, "test")                        # déjà déclaré
        for ds in ("reference", "inconnu"):
            with self.assertRaises(D.DatasetError):
                D.write_marker(os.path.join(self.tmp, ds), ds)
        with self.assertRaises(D.DatasetError):
            D.write_marker(os.path.join(self.tmp, "r"), "real")   # real hors de meta/db
        with FakeRealDb(self.tmp, with_marker=False) as fake:
            sub = os.path.join(fake.path, "sous-dossier")
            with self.assertRaises(D.DatasetError):
                D.write_marker(sub, "test")                      # test dans (le faux) meta/db
            with self.assertRaises(D.DatasetError):
                D.write_marker(fake.path, "simulation")
            self.assertFalse(os.path.exists(sub))
            self.assertFalse(os.path.exists(os.path.join(fake.path, D.MARKER)))

    def test_marqueur_absent_ou_invalide(self):
        d = os.path.join(self.tmp, "x")
        os.makedirs(d)
        self.assertEqual(D.read_marker(d)[0], None)
        with open(os.path.join(d, D.MARKER), "w") as f:
            f.write('{"dataset": "reference"}')
        ds, why = D.read_marker(d)
        self.assertIsNone(ds)
        self.assertIn("invalide", why)

    def test_init_db_cli(self):
        d = os.path.join(self.tmp, "sim")
        self.assertEqual(cli.main(["init-db", d, "--dataset", "simulation"]), 0)
        self.assertEqual(Store(d).dataset, "simulation")
        self.assertEqual(cli.main(["init-db", d, "--dataset", "test"]), 2)        # dossier non vide
        with FakeRealDb(self.tmp) as fake:
            z = os.path.join(fake.path, "z")
            self.assertEqual(cli.main(["init-db", z, "--dataset", "test"]), 2)
            self.assertFalse(os.path.exists(z))


class ImportParJeuTests(RealDbIntactMixin, TmpMixin, unittest.TestCase):
    def test_enregistrements_etiquetes(self):
        rep = run_import(self.store, self.index, doc())
        for name in D.TAGGED_TABLES:
            recs = self.store.all(name)
            self.assertTrue(recs)
            self.assertTrue(all(r["dataset"] == "test" for r in recs), name)
        self.assertEqual(self.store.get("import_runs", rep["run_id"])["dataset"], "test")
        self.assertEqual(check(self.store, self.index), [])

    def test_jeu_different_du_dossier_refuse(self):
        before = state(self.store)
        for ds in ("real", "simulation", "reference", "inconnu"):
            with self.assertRaises(ImportError_):
                run_import(self.store, self.index, doc(dataset=ds))
        self.assertEqual(state(self.store), before)            # rien n'a été écrit

    def test_dossier_sans_marqueur_refuse(self):
        d = os.path.join(self.tmp, "sans")
        os.makedirs(d)
        shutil.copy(os.path.join(REAL_DB_DIR, "sources.jsonl"), d)
        s = Store(d)
        with self.assertRaises(ImportError_) as cm:
            run_import(s, self.index, doc())
        self.assertIn("non déclaré", str(cm.exception))
        with self.assertRaises(D.DatasetError):
            population(s, dataset="test")

    def test_population_exige_le_jeu_du_dossier(self):
        run_import(self.store, self.index, doc())
        for ds in ("real", "reference", "simulation"):
            with self.assertRaises(D.DatasetError):
                population(self.store, dataset=ds)
        self.assertEqual(population(self.store, dataset="test")["dataset"], "test")

    def test_integrite_enregistrements_d_un_autre_jeu(self):
        run_import(self.store, self.index, doc())
        t, e, m = self.store.all("tournaments")[0], self.store.all("entries")[0], self.store.all("matches")[0]
        t["dataset"] = "real"
        del e["dataset"]
        m["dataset"] = "reference"
        errs = check(self.store, self.index)
        self.assertTrue(any("jeu « real » dans un dossier « test »" in x for x in errs))
        self.assertTrue(any("antérieur au format 2" in x for x in errs))
        self.assertTrue(any("« reference » stocké" in x for x in errs))
        st = population(self.store, dataset="test")
        self.assertIn("dataset_mismatch", st["entries"][e["id"]]["reasons"])
        self.assertIn("dataset_mismatch", st["matches"][m["id"]]["reasons"])

    def test_fusion_et_rapprochement_entre_jeux_refuses(self):
        run_import(self.store, self.index, doc())
        run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament={"name": "Autre tournoi", "date": "2026-12-20"}))
        a, b = self.store.all("tournaments")
        self.assertEqual((a["status"], b["status"]), ("active", "active"))
        b["dataset"] = "simulation"                     # forcé à la main : impossible par l'import
        before = state(self.store)
        self.assertEqual(match_level(a, b)[0], None)
        with self.assertRaises(MergeError):
            merge_tournaments(self.store, b["id"], a["id"], level="certain", score=1.0, reasons=[], by="test")
        self.assertEqual(state(self.store), before)


class MetaDbSimuleTests(RealDbIntactMixin, unittest.TestCase):
    """Règles propres à meta/db, vérifiées sur un dossier temporaire qui joue son rôle (P2)."""
    def setUp(self):
        super().setUp()
        os.environ["META_PSEUDO_KEY"] = KEY
        self.tmp = tempfile.mkdtemp()
        self.index = card_index()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().tearDown()

    def _hand_marked_real(self, name):
        """Dossier hors de meta/db dont le marqueur « real » a été écrit à la main."""
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        shutil.copy(os.path.join(REAL_DB_DIR, "sources.jsonl"), d)
        with open(os.path.join(d, D.MARKER), "w") as f:
            f.write('{"dataset": "real"}')
        return d

    def test_meta_db_n_accepte_que_real(self):
        with FakeRealDb(self.tmp) as fake:
            s = Store(fake.path)
            for ds in ("test", "simulation", "reference"):
                with self.assertRaises(ImportError_):
                    run_import(s, self.index, doc(dataset=ds))
            self.assertEqual(s.all("tournaments"), [])
            rep = run_import(s, self.index, doc(dataset="real"))
            self.assertEqual(rep["status"], "imported")
            self.assertTrue(all(t["dataset"] == "real" for t in s.all("tournaments")))
            self.assertEqual(population(s, dataset="real")["dataset"], "real")
            for ds in ("test", "simulation"):
                with self.assertRaises(D.DatasetError):
                    population(s, dataset=ds)

    def test_meta_db_avec_un_autre_marqueur_est_une_erreur(self):
        with FakeRealDb(self.tmp, with_marker=False) as fake:
            with open(os.path.join(fake.path, D.MARKER), "w") as f:
                f.write('{"dataset": "test"}')
            s = Store(fake.path)
            self.assertTrue(any("doit être déclaré « real »" in x for x in D.check_store(s)))
            with self.assertRaises(ImportError_):
                run_import(s, self.index, doc())
            with self.assertRaises(D.DatasetError):
                population(s, dataset="test")

    def test_real_marque_a_la_main_hors_de_meta_db_refuse(self):
        with FakeRealDb(self.tmp):
            s = Store(self._hand_marked_real("ailleurs"))
            self.assertEqual(s.dataset, "real")
            with self.assertRaises(ImportError_) as cm:
                run_import(s, self.index, doc(dataset="real"))
            self.assertIn("hors de meta/db", str(cm.exception))
            self.assertEqual(s.all("tournaments"), [])
            with self.assertRaises(D.DatasetError):
                population(s, dataset="real")
            self.assertTrue(any("hors de meta/db" in x for x in D.check_store(s)))

    def test_lien_symbolique_vers_un_autre_dossier(self):
        with FakeRealDb(self.tmp) as fake:
            other = self._hand_marked_real("autre")
            link = os.path.join(self.tmp, "lien")
            os.symlink(other, link)                              # lien qui ne mène pas à meta/db
            with self.assertRaises(ImportError_):
                run_import(Store(link), self.index, doc(dataset="real"))
            via = os.path.join(self.tmp, "via")
            os.symlink(fake.path, via)                           # lien qui mène bien à meta/db : même dossier
            self.assertTrue(D.is_real_db(via))

    def test_meta_db_lui_meme_lien_symbolique_refuse(self):
        target = self._hand_marked_real("cible")
        link = os.path.join(self.tmp, "meta-db-lien")
        os.symlink(target, link)
        from unittest import mock
        with mock.patch.object(D, "DB_DIR", link), mock.patch.object(D, "REAL_DB", os.path.realpath(link)):
            s = Store(link)
            with self.assertRaises(ImportError_) as cm:
                run_import(s, self.index, doc(dataset="real"))
            self.assertIn("lien symbolique", str(cm.exception))
            with self.assertRaises(D.DatasetError):
                population(s, dataset="real")
            self.assertTrue(any("lien symbolique" in x for x in D.check_store(s)))


if __name__ == "__main__":
    unittest.main()
