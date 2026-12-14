"""Étape 1, palier C, tâche C1 : empreintes des entrées (décisions D2 et D3).
Dossiers temporaires fictifs seulement ; le vrai meta/db n'est jamais lu par ces tests."""
import json
import os
import random
import shutil
import tempfile
import unittest

from meta.engine.cards import CardIndex
from meta.engine.store import JOURNAL, TABLES, Store
from meta.engine.stats import fingerprints as F
from meta.engine.stats.scope import prepare
from meta.engine.tests import demo
from meta.engine.tests import helpers as H


class Base(unittest.TestCase):
    def setUp(self):
        self.real_before = H.real_db_fingerprint()
        self.tmp = tempfile.mkdtemp(prefix="palier-c-")
        os.environ["META_PSEUDO_KEY"] = H.KEY
        self.index = H.card_index()
        self.root = os.path.join(self.tmp, "db")
        demo.build(self.root, "test", self.index)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.assertEqual(H.real_db_fingerprint(), self.real_before, "le vrai meta/db a été modifié")

    def copy(self, name):
        dst = os.path.join(self.tmp, name)
        shutil.copytree(self.root, dst)
        return dst


def permute_lines(root, seed=7):
    """Réécrit chaque table dans un autre ordre de lignes (et avec une mise en forme différente)."""
    rnd = random.Random(seed)
    for t in TABLES:
        p = os.path.join(root, t + ".jsonl")
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as f:
            lines = [json.loads(x) for x in f if x.strip()]
        rnd.shuffle(lines)
        with open(p, "w", encoding="utf-8") as f:
            for rec in lines:
                f.write(json.dumps(rec, ensure_ascii=False, indent=None, separators=(", ", ": ")) + "\n\n")


class EmpreinteDuDossierTests(Base):
    def test_independante_de_l_ordre_des_lignes_et_de_la_mise_en_forme(self):
        other = self.copy("permute")
        permute_lines(other)
        self.assertNotEqual(F.file_sha256(os.path.join(other, "entries.jsonl")),
                            F.file_sha256(os.path.join(self.root, "entries.jsonl")))
        self.assertEqual(F.db_fingerprint(other), F.db_fingerprint(self.root))

    def test_change_avec_le_contenu(self):
        base = F.db_fingerprint(self.root)
        for table, mutate in (("entries", lambda r: dict(r, rank=(r.get("rank") or 0) + 100)),
                              ("periods", lambda r: dict(r, label=r.get("label", "") + " ")),
                              ("sources", lambda r: dict(r, extra_field=None))):
            other = self.copy("m-" + table)
            p = os.path.join(other, table + ".jsonl")
            with open(p, encoding="utf-8") as f:
                lines = [json.loads(x) for x in f if x.strip()]
            lines[0] = mutate(lines[0])
            with open(p, "w", encoding="utf-8") as f:
                f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in lines)
            self.assertNotEqual(F.db_fingerprint(other), base, table)

    def test_marqueur_compris_readme_exclu(self):
        base = F.db_fingerprint(self.root)
        other = self.copy("readme")
        with open(os.path.join(other, "README.md"), "w") as f:
            f.write("documentation\n")
        self.assertEqual(F.db_fingerprint(other), base)
        other = self.copy("marker")
        with open(os.path.join(other, "_dataset.json"), "w") as f:
            f.write('{"dataset": "simulation"}\n')
        self.assertNotEqual(F.db_fingerprint(other), base)

    def test_table_absente_egale_table_vide(self):
        a = self.copy("absente")
        b = self.copy("vide")
        for root in (a, b):
            p = os.path.join(root, "disputes.jsonl")
            if os.path.exists(p):
                os.remove(p)
        open(os.path.join(b, "disputes.jsonl"), "w").close()
        self.assertEqual(F.db_fingerprint(a), F.db_fingerprint(b))

    def test_fichier_inattendu_journal_ou_temporaire_refuse(self):
        for name in (JOURNAL, ".entries.abc.tmp", "notes.txt"):
            other = self.copy("x" + str(abs(hash(name))))
            with open(os.path.join(other, name), "w") as f:
                f.write("{}")
            with self.assertRaises(F.FingerprintError, msg=name):
                F.db_fingerprint(other)
        other = self.copy("sousdossier")
        os.makedirs(os.path.join(other, "archive"))
        with self.assertRaises(F.FingerprintError):
            F.db_fingerprint(other)

    def test_json_illisible_refuse(self):
        other = self.copy("illisible")
        with open(os.path.join(other, "entries.jsonl"), "a") as f:
            f.write("{pas du json\n")
        with self.assertRaises(F.FingerprintError):
            F.db_fingerprint(other)

    def test_textes_non_normalises(self):
        """Aucune normalisation Unicode : « é » composé et décomposé donnent deux empreintes."""
        a, b = self.copy("nfc"), self.copy("nfd")
        for root, txt in ((a, "Clé"), (b, "Clé")):
            with open(os.path.join(root, "sources.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"id": "src-x", "name": txt}, ensure_ascii=False) + "\n")
        self.assertNotEqual(F.db_fingerprint(a), F.db_fingerprint(b))


class AutresEmpreintesTests(Base):
    def test_entrees_d_une_execution(self):
        s = Store(self.root)
        prep = prepare(s, "test", index=self.index)
        run = F.inputs(s, self.index, prep)
        self.assertEqual(set(run["indicateur"]), {"meta_db_sha256", "cartes_sha256", "politique_population_sha256",
                                                  "table_periodes_sha256"})              # décision 5
        for k, v in run["indicateur"].items():
            self.assertEqual(run["complet"][k], v, k)
        self.assertEqual(run["indicateur"]["cartes_sha256"], self.index.identity_sha256)
        self.assertEqual(run["complet"]["meta_db_sha256"], F.db_fingerprint(self.root))
        for k, v in run["complet"].items():
            if k.endswith("_sha256") and v is not None:
                self.assertRegex(v, r"^[0-9a-f]{64}$", k)
        self.assertEqual(run["complet"]["meta_db_schema"], "meta-db-v1")

    def test_politique_et_table_des_periodes(self):
        s = Store(self.root)
        a = F.inputs(s, self.index, prepare(s, "test", index=self.index))["complet"]
        b = F.inputs(s, self.index, prepare(s, "test", index=self.index,
                                            policy={"exclude_contested": False}))["complet"]
        self.assertNotEqual(a["politique_population_sha256"], b["politique_population_sha256"])
        self.assertEqual(a["table_periodes_sha256"], b["table_periodes_sha256"])
        p = dict(s.all("periods")[0], label="autre libellé")
        s.put("periods", p)
        self.assertNotEqual(F.periods_fingerprint(s), a["table_periodes_sha256"])

    def test_base_de_cartes_identite_independante_de_la_mise_en_forme(self):
        src = os.path.join(H.FIX, "cards.json")
        with open(src, encoding="utf-8") as f:
            data = json.load(f)
        alt = os.path.join(self.tmp, "cards-indent.json")
        with open(alt, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=3)
        a, b = CardIndex.load(src), CardIndex.load(alt)
        self.assertEqual(a.identity_sha256, b.identity_sha256)
        self.assertNotEqual(a.file_sha256, b.file_sha256)


if __name__ == "__main__":
    unittest.main()
