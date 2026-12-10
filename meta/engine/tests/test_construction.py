"""Étape 1, palier B : reproductibilité de grille-v1.json et registre-v1.json (correction 7).

Le script stats/build.py reconstruit les deux fichiers à partir des exports figés du cahier
rev 84 (stats/sources/). Reconstruire doit donner exactement les mêmes octets, sans modifier
les exports. Aucune donnée réelle."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from meta.engine.stats import build as B
from meta.engine.stats import grid as G
from meta.engine.stats import registry as R

# empreintes des fichiers d'export tels que recopiés de la révision 84 (octets du fichier)
SOURCES_SHA256 = {
    "cahier-rev84-grille.json": "368107def2c3a817910704c39acb2b8b617acc61f9a76e33f689521532c05cd5",
    "cahier-rev84-listes.json": "88f807ef098cdc0efd8b6c85bb821fc445f528dbf68e0ec455682e4d2aa79338",
}


def file_sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


class ConstructionTests(unittest.TestCase):
    def test_exports_figes_inchanges(self):
        self.assertEqual(sorted(os.listdir(B.SOURCES)), sorted(SOURCES_SHA256))
        for name, sha in SOURCES_SHA256.items():
            self.assertEqual(file_sha(os.path.join(B.SOURCES, name)), sha, name)

    def test_reconstruction_identique_octet_pour_octet(self):
        g, r = B.build()
        self.assertEqual(g.encode("utf-8"), read_bytes(B.GRID_OUT))
        self.assertEqual(r.encode("utf-8"), read_bytes(B.REGISTRY_OUT))

    def test_deux_reconstructions_identiques_et_exports_intacts(self):
        before = {n: file_sha(os.path.join(B.SOURCES, n)) for n in SOURCES_SHA256}
        self.assertEqual(B.build(), B.build())
        self.assertEqual({n: file_sha(os.path.join(B.SOURCES, n)) for n in SOURCES_SHA256}, before)

    def test_reconstruction_dans_un_dossier_temporaire(self):
        """Le mode écriture produit les mêmes fichiers, sans toucher ceux du dépôt."""
        tmp = tempfile.mkdtemp(prefix="meta-build-")
        self.addCleanup(shutil.rmtree, tmp, True)
        g_out, r_out = os.path.join(tmp, "grille-v1.json"), os.path.join(tmp, "registre-v1.json")
        repo = (file_sha(B.GRID_OUT), file_sha(B.REGISTRY_OUT))
        with mock.patch.object(B, "GRID_OUT", g_out), mock.patch.object(B, "REGISTRY_OUT", r_out), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(B.main([]), 0)
            self.assertEqual(B.main(["--check"]), 0)
        self.assertEqual(read_bytes(g_out), read_bytes(B.GRID_OUT))
        self.assertEqual(read_bytes(r_out), read_bytes(B.REGISTRY_OUT))
        self.assertEqual((file_sha(B.GRID_OUT), file_sha(B.REGISTRY_OUT)), repo)

    def test_verification_detecte_une_difference(self):
        tmp = tempfile.mkdtemp(prefix="meta-build-")
        self.addCleanup(shutil.rmtree, tmp, True)
        g_out = os.path.join(tmp, "grille-v1.json")
        shutil.copy(B.GRID_OUT, g_out)
        with open(g_out, "a", encoding="utf-8") as f:
            f.write(" ")
        with mock.patch.object(B, "GRID_OUT", g_out), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(B.main(["--check"]), 1)
        self.assertIn("DIFFÉRENT : ", out.getvalue())

    def test_les_exports_sont_les_vraies_entrees(self):
        """Changer une phrase de l'export change la grille construite (et son empreinte)."""
        tmp = tempfile.mkdtemp(prefix="meta-build-")
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(B.GRID_EXPORT, encoding="utf-8") as f:
            ex = json.load(f)
        ex["rows"][6][6] = ex["rows"][6][6] + " (modifié)"            # remarque de la ligne 7
        alt = os.path.join(tmp, "grille.json")
        with open(alt, "w", encoding="utf-8") as f:
            json.dump(ex, f, ensure_ascii=False)
        with mock.patch.object(B, "GRID_EXPORT", alt):
            g, _ = B.build()
        self.assertNotEqual(g, B.build()[0])

    def test_fichiers_charges_par_le_moteur(self):
        g, r = G.load(), R.load()
        self.assertEqual(g.sha256, file_sha(B.GRID_OUT))
        self.assertEqual(r.sha256, file_sha(B.REGISTRY_OUT))
        with open(B.GRID_EXPORT, encoding="utf-8") as f:
            self.assertEqual(g.data["export_sha256"], B.sha(json.load(f)))


if __name__ == "__main__":
    unittest.main()
