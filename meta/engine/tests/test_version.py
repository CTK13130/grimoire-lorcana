"""Étape 1, T1.0 : numéro de version, canal et empreinte du code du moteur."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from meta.engine import cli, version as V
from meta.engine.tests.helpers import real_db_fingerprint


class VersionTests(unittest.TestCase):
    def setUp(self):
        self._real = real_db_fingerprint()
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.assertEqual(real_db_fingerprint(), self._real)

    def copy_engine(self):
        dst = os.path.join(self.tmp, "engine")
        shutil.copytree(V.ENGINE_DIR, dst, ignore=shutil.ignore_patterns("__pycache__"))
        return dst

    def test_numero_et_canal(self):
        self.assertEqual(V.channel("0.2.0"), "stable")
        self.assertEqual(V.channel("0.2.0-dev"), "dev")
        self.assertEqual(V.channel("0.2.0-preview.1"), "preview")
        self.assertEqual(V.channel("10.0.12-preview.23"), "preview")
        for bad in ("", None, "0.2", "v0.2.0", "0.2.0-beta", "0.2.0-preview", "0.2.0-preview.0", "01.2.0",
                    "0.2.0-dev.1", " 0.2.0"):
            with self.assertRaises(V.VersionError, msg=bad):
                V.channel(bad)
        V.channel(V.ENGINE_VERSION)                          # le numéro livré est bien formé

    def test_empreinte_stable_et_sensible(self):
        root = self.copy_engine()
        h = V.code_fingerprint(root)
        self.assertEqual(h, V.code_fingerprint(root))              # deux lectures : même empreinte
        self.assertEqual(h, V.code_fingerprint(V.ENGINE_DIR))      # copie fidèle : même empreinte
        with open(os.path.join(root, "tests", "nouveau_test.py"), "w") as f:
            f.write("# les tests ne font pas partie du code du moteur\n")
        os.makedirs(os.path.join(root, "__pycache__"), exist_ok=True)
        with open(os.path.join(root, "__pycache__", "x.py"), "w") as f:
            f.write("x = 1\n")
        with open(os.path.join(root, "README.md"), "a") as f:
            f.write("\nnote\n")
        self.assertEqual(V.code_fingerprint(root), h)               # tests, cache, documentation : sans effet
        p = os.path.join(root, "stats", "scope.py")
        with open(p, "a") as f:
            f.write("\n# un octet de plus\n")
        self.assertNotEqual(V.code_fingerprint(root), h)            # un fichier du moteur change : empreinte changée
        os.rename(os.path.join(root, "records.py"), os.path.join(root, "records_renomme.py"))
        self.assertNotIn("records.py", V.code_files(root))

    def test_fichiers_du_moteur(self):
        files = V.code_files()
        self.assertIn("version.py", files)
        self.assertIn("stats/scope.py", files)
        self.assertFalse(any(f.startswith("tests/") for f in files))
        self.assertEqual(files, sorted(files))

    def test_commande_version(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["--db", os.path.join(self.tmp, "absent"), "version"])   # aucun dossier ouvert
        self.assertEqual(rc, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data, V.info())
        self.assertEqual(set(data), {"version", "channel", "code_sha256", "files"})
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "absent")))


if __name__ == "__main__":
    unittest.main()
