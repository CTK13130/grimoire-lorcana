import os
import shutil
import tempfile
import unittest


def snapshot(root):
    out = {}
    for f in sorted(os.listdir(root)):
        with open(os.path.join(root, f), "rb") as fh:
            out[f] = fh.read()
    return out

from meta.engine.importer import run_import
from meta.engine.store import Store
from meta.engine.tests.helpers import KEY, card_index, doc, new_store


class StoreTests(unittest.TestCase):
    def setUp(self):
        os.environ["META_PSEUDO_KEY"] = KEY

    def _build(self):
        tmp = tempfile.mkdtemp()
        s = new_store(tmp)
        ix = card_index()
        run_import(s, ix, doc(), now="2026-12-09")
        run_import(s, ix, doc(tournament={"date": "2026-12-09"}, collected_at="2026-12-10"), now="2026-12-10")
        s.save()
        out = snapshot(s.root)
        return tmp, s, out

    def test_donnees_reproductibles(self):
        t1, _, a = self._build()
        t2, _, b = self._build()
        self.assertEqual(a, b)  # mêmes fichiers d'entrée -> mêmes octets dans meta/db/
        shutil.rmtree(t1)
        shutil.rmtree(t2)

    def test_relecture_et_reecriture_identiques(self):
        tmp, s, a = self._build()
        Store(s.root).save()
        b = snapshot(s.root)
        self.assertEqual(a, b)
        shutil.rmtree(tmp)

    def test_id_en_double_detecte(self):
        tmp = tempfile.mkdtemp()
        with open(os.path.join(tmp, "entries.jsonl"), "w") as f:
            f.write('{"id":"e_1"}\n{"id":"e_1"}\n')
        with self.assertRaises(ValueError):
            Store(tmp)
        shutil.rmtree(tmp)

    def test_depot_meta_db_valide(self):
        """Les données réelles du dépôt se relisent sans erreur."""
        root = os.path.join(os.path.dirname(__file__), "..", "..", "db")
        Store(root)


if __name__ == "__main__":
    unittest.main()
