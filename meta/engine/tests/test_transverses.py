"""Étape 1, palier C, tâches C6 et C7 : tests transverses 3 à 6 du socle, contrat de lecture du
futur onglet Deck → Coach, et preuve d'indépendance des barrières B1 à B5.

Preuve d'indépendance : pour chaque barrière Bi et chacun de ses scénarios de contournement,
  1. les cinq barrières neutralisées : la fuite se produit (le scénario est réel et la
     neutralisation effective) ;
  2. Bi seule active, les quatre autres réellement neutralisées dans le code exécuté (remplacées
     par des fonctions qui laissent tout passer ; l'étape 1 a vérifié que chacune est bien sur le
     chemin du scénario et a été appelée) : la fuite est empêchée ;
  3. toutes actives : la fuite est empêchée.
Fuite : un fichier meta-stats.json (nom réservé au jeu real) présent après le scénario.
Jeux fictifs seulement ; le faux meta/db « real » est un dossier temporaire (FakeRealDb)."""
import ast
import contextlib
import datetime
import json
import os
import shutil
import unittest
from unittest import mock

from meta.engine import dataset as D
from meta.engine.stats import fingerprints as F
from meta.engine.stats import output as O
from meta.engine.stats import reader as RD
from meta.engine.tests import demo
from meta.engine.tests.test_empreintes import permute_lines
from meta.engine.tests.test_sorties import Base

BARRIERS = ("B1", "B2", "B3", "B4", "B5")


def _pass_all(*a, **k):
    return []


def neutralizers(name):
    """Remplacements qui désactivent réellement une barrière dans le code exécuté."""
    if name == "B1":
        return [mock.patch("meta.engine.stats.scope.require_dataset", return_value=None),
                mock.patch("meta.engine.population.require_dataset", return_value=None),
                mock.patch("meta.engine.integrity.check_store", return_value=[])]
    if name == "B2":                       # pire cas : noms réservés au réel pour tout jeu stockable
        return [mock.patch.object(O, "_b2_noms", side_effect=lambda store, ds: O.file_names("real"))]
    target = {"B3": "_b3_rattachement", "B4": "_b4_jeu", "B5": "_b5_relecture"}[name]
    return [mock.patch.object(O, target, side_effect=_pass_all)]


class IsolationBase(Base):
    def run_scenario(self, scenario, active):
        """Exécute le scénario avec les seules barrières `active` ; rend (fuite, mocks neutralisés)."""
        out = os.path.join(self.tmp, "iso-" + "-".join(active or ["aucune"]))
        shutil.rmtree(out, ignore_errors=True)
        mocks, self.stopped_by = {}, None
        with contextlib.ExitStack() as st:
            for b in BARRIERS:
                if b not in active:
                    mocks[b] = [st.enter_context(p) for p in neutralizers(b)]
            try:
                scenario(out)
            except (O.OutputRefused, RD.ReadRefused) as e:
                self.stopped_by = str(e)
        leaked = os.path.exists(os.path.join(out, "meta-stats.json"))
        return leaked, mocks

    def prove_alone(self, barrier, scenario, marker="same"):
        leaked, mocks = self.run_scenario(scenario, [])
        self.assertTrue(leaked, f"{barrier} : le scénario ne fuit pas même sans barrière")
        for b, ms in mocks.items():
            self.assertTrue(any(m.called for m in ms), f"{b} n'était pas sur le chemin du scénario")
        leaked, mocks = self.run_scenario(scenario, [barrier])
        self.assertFalse(leaked, f"{barrier} seule n'arrête pas le scénario")
        marker = barrier if marker == "same" else marker
        if marker is None:                                     # B2 : écrit, mais jamais sous un nom réservé
            self.assertIsNone(self.stopped_by)
        else:                                                  # arrêté par cette barrière, et non par une autre
            self.assertIn(marker + " :", self.stopped_by or "", self.stopped_by)
        self.assertEqual(sorted(mocks), sorted(set(BARRIERS) - {barrier}))   # les quatre autres neutralisées
        leaked, _ = self.run_scenario(scenario, list(BARRIERS))
        self.assertFalse(leaked)


# ============================================================= indépendance B1 à B5 ====
class IndependanceTests(IsolationBase):
    def fake_marker_real(self):
        """Dossier temporaire fictif dont le marqueur « real » est écrit à la main (hors meta/db)."""
        root = os.path.join(self.tmp, "faux-reel-a-la-main")
        demo.build(root, "test", self.index)
        with open(os.path.join(root, D.MARKER), "w", encoding="utf-8") as f:
            f.write('{"dataset": "real"}\n')
        return root

    def test_b1_seule(self):
        """Marqueur « real » écrit à la main hors de meta/db, avec un indicateur calculé sur ces
        données fictives et réétiqueté « real »."""
        root = self.fake_marker_real()
        ind = self.ind(self.root, "test")["indicator"]
        forged = dict(ind, scope=dict(ind["scope"], dataset="real"))
        self.prove_alone("B1", lambda out: O.write(root, self.index, out, "real", [forged]))

    def test_b2_seule(self):
        ind = self.ind(self.root, "test")
        self.prove_alone("B2", lambda out: O.write(self.root, self.index, out, "test", [ind]), marker=None)

    def test_b2_seule_chemin_reel(self):
        """B2 a son propre contrôle du chemin réel : marqueur « real » écrit à la main, B1 neutralisée."""
        root = self.fake_marker_real()
        ind = self.ind(self.root, "test")["indicator"]
        forged = dict(ind, scope=dict(ind["scope"], dataset="real"))
        leaked, _ = self.run_scenario(lambda out: O.write(root, self.index, out, "real", [forged]), [])
        self.assertTrue(leaked)
        with mock.patch.object(O, "file_names", wraps=O.file_names):
            leaked, mocks = self.run_scenario(lambda out: O.write(root, self.index, out, "real", [forged]), ["B2"])
        self.assertFalse(leaked)
        self.assertIn("B2 :", self.stopped_by)
        self.assertIn("B1", mocks)

    def test_b3_seule(self):
        fake = self.fake_real()
        ind = self.ind(fake, "real")["indicator"]
        forged = dict(ind, scope=dict(ind["scope"], period_id="periode-inventee"))
        self.prove_alone("B3", lambda out: O.write(fake, self.index, out, "real", [forged]))

    def test_b3_seule_indicateur_calcule_sur_des_donnees_fictives(self):
        """Indicateur calculé sur un dossier test (un tournoi de plus) puis réétiqueté « real »."""
        fake = self.fake_real()
        demo.H.new_store  # noqa: B018 (rappel : jamais meta/db)
        from meta.engine.importer import run_import
        from meta.engine.store import Store
        s = Store(self.root)
        run_import(s, self.index, demo.H.doc(collected_at="2026-12-08", tournament={"name": "Coupe Bonus",
                   "date": "2026-11-28", "structure": {"rounds": 5, "best_of": 1, "top_cut": 0}},
                   entries=demo.players(3, "Bonus"), matches=[]), now="2026-12-09")
        s.save()
        ind = self.ind(self.root, "test")["indicator"]
        forged = dict(ind, scope=dict(ind["scope"], dataset="real"),
                      sample=dict(ind["sample"]), excluded=ind["excluded"])
        self.prove_alone("B3", lambda out: O.write(fake, self.index, out, "real", [forged]))

    def test_b4_seule(self):
        fake = self.fake_real()
        ind = self.ind(self.root, "test")["indicator"]                         # calculé sur un dossier test
        self.prove_alone("B4", lambda out: O.write(fake, self.index, out, "real", [ind]))

    def test_b5_seule_a_l_ecriture(self):
        fake = self.fake_real()
        ind = self.ind(self.root, "test")["indicator"]
        self.prove_alone("B5", lambda out: O.write(fake, self.index, out, "real", [ind]))

    def test_b5_seule_a_la_lecture(self):
        """Fichier test renommé en meta-stats.json : seul le lecteur peut le refuser."""
        src = os.path.join(self.tmp, "src")
        O.write(self.root, self.index, src, "test")

        def scenario(out):
            os.makedirs(out, exist_ok=True)
            shutil.copy(os.path.join(src, "meta-stats.test.json"), os.path.join(out, "meta-stats.json"))
            try:
                RD.lire("coach", os.path.join(out, "meta-stats.json"))
            except RD.ReadRefused:
                os.remove(os.path.join(out, "meta-stats.json"))           # le consommateur rejette le fichier
                raise
        with mock.patch.object(RD, "check_document", side_effect=_pass_all):
            leaked, _ = self.run_scenario(scenario, [])
        self.assertTrue(leaked)
        leaked, _ = self.run_scenario(scenario, ["B5"])
        self.assertFalse(leaked)

    def test_limite_connue_b1_b2_meme_chemin_de_reference(self):
        """Limite conservée : B1 et B2 dépendent du même chemin de référence de meta/db. Si ce chemin
        désigne un autre dossier (c'est ce que fait FakeRealDb), B1 et B2 l'acceptent ensemble ;
        B3, B4 et B5 arrêtent encore tout indicateur fictif."""
        fake = self.fake_real()
        res = O.write(fake, self.index, os.path.join(self.tmp, "limite"), "real")
        self.assertIn("meta-stats.json", res["fichiers"])
        ind = self.ind(self.root, "test")["indicator"]
        with self.assertRaises(O.OutputRefused):
            O.write(fake, self.index, os.path.join(self.tmp, "limite2"), "real", [ind])

    def test_b5_ne_prouve_pas_l_authenticite(self):
        """Limite conservée : un fichier modifié à la main de façon cohérente passe B5."""
        out = os.path.join(self.tmp, "main")
        O.write(self.root, self.index, out, "test")
        p = os.path.join(out, "meta-stats.test.json")
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
        doc["empreintes"]["meta_db_sha256"] = "f" * 64                       # empreinte inventée, cohérente
        text = O.serialize(doc)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        self.assertEqual(RD.check_document(doc, "public", "test"), [])         # seul, le fichier paraît sain
        probs = RD.verify_publication(out, "test")                             # la paire le trahit ici
        self.assertTrue(any("ne correspond pas" in x or "différente" in x for x in probs), probs)

    def test_lecteur_ecrit_sans_l_ecrivain(self):
        with open(RD.__file__, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                mods.update(a.name for a in n.names)
                mods.add(n.module or "")
            elif isinstance(n, ast.Import):
                mods.update(a.name for a in n.names)
        self.assertFalse({"output", "reliability", "fingerprints"} & {m.split(".")[-1] for m in mods}, mods)


# ===================================================== contrat de lecture Deck → Coach ====
class ContratCoachTests(Base):
    def setUp(self):
        super().setUp()
        self.fake = self.fake_real()

    def publish(self, inds=(), name="pub"):
        out = os.path.join(self.tmp, name)
        O.write(self.fake, self.index, out, "real", inds)
        return os.path.join(out, "meta-stats.json")

    def tamper(self, path, fn):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        fn(doc)
        with open(path, "w", encoding="utf-8") as f:
            f.write(O.serialize(doc))

    def test_taux_toujours_avec_le_niveau_des_pilotes(self):
        wr = self.ind(self.fake, "real", iid="perf.wr[A]", answers={}, effectif_minimum=60)
        pl = self.ind(self.fake, "real", iid="perf.pilot_level[A]", answers={}, effectif_minimum=60)
        got = RD.lire("coach", self.publish([wr, pl]))
        self.assertEqual([i["id"] for i in got["autorises"]], ["perf.wr[A]"])
        self.assertEqual({k: v["id"] for k, v in got["complements"].items()}, {"perf.wr[A]": "perf.pilot_level[A]"})
        got = RD.lire("coach", self.publish([wr], "seul"))
        self.assertEqual((got["autorises"], got["refus"]), ([], [("perf.wr[A]", "complement_obligatoire_absent")]))
        got = RD.lire("coach", self.publish([pl], "pl"))
        self.assertEqual((got["autorises"], got["complements"]), ([], {}))
        got = RD.lire("meta_evolution", self.publish([wr], "me"))
        self.assertEqual([i["id"] for i in got["autorises"]], ["perf.wr[A]"])

    def test_jamais_le_fichier_expert_ni_un_autre_jeu(self):
        p = self.publish()
        with self.assertRaises(RD.ReadRefused):
            RD.lire("coach", os.path.join(os.path.dirname(p), "meta-stats-expert.json"))
        with self.assertRaises(RD.ReadRefused):
            RD.lire("coach", p, dataset="test")
        with self.assertRaises(RD.ReadRefused):
            RD.lire("appli", p)
        self.assertEqual(RD.lire("coach", p)["autorises"], [])               # étape 1 : aucun constat

    def test_journal_present(self):
        p = self.publish()
        open(os.path.join(os.path.dirname(p), ".meta-stats.ecriture.json"), "w").close()
        with self.assertRaises(RD.ReadRefused):
            RD.lire("coach", p)

    def test_regles_falsifiees(self):
        p = self.publish()
        self.tamper(p, lambda d: d["regles_de_lecture"]["lecteurs"]["coach"]["liste_blanche"].append("perf.gwr"))
        with self.assertRaises(RD.ReadRefused) as cm:
            RD.lire("coach", p)
        self.assertIn("règles de lecture", str(cm.exception))

    def test_liste_blanche_ne_leve_aucun_blocage(self):
        """ev_observed forgé « publiable faible » dans le fichier publiable : refusé à la lecture."""
        share = self.ind(self.fake, "real")
        p = self.publish([share])

        def forge(d):
            d["indicateurs"][0]["id"] = "matchup.ev_observed[A]"
            d["indicateurs"][0]["module"] = 4
        self.tamper(p, forge)
        with self.assertRaises(RD.ReadRefused) as cm:
            RD.lire("coach", p)
        self.assertIn("regle_non_validee", str(cm.exception))
        for iid, mod in (("perf.compare[A][B]", 5), ("deck.core[A]", 2), ("evo.slope[A]", 6)):
            q = self.publish([share], "p-" + iid[:8])
            self.tamper(q, lambda d, i=iid, m=mod: d["indicateurs"][0].update(id=i, module=m))
            with self.assertRaises(RD.ReadRefused, msg=iid):
                RD.lire("coach", q)

    def test_fichier_modifie_hors_forme(self):
        p = self.publish()
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        with self.assertRaises(RD.ReadRefused):
            RD.lire("coach", p)


# ======================================================== tests transverses 3 à 6 ====
class TransversesTests(Base):
    def outputs(self, out):
        return {f: F.file_sha256(os.path.join(out, f)) for f in sorted(os.listdir(out))}

    def test_6_reproductibilite_ordre_des_lignes_et_horloge(self):
        rs = [self.ind(self.root, "test"), self.ind(self.root, "test", iid="deck.core[A]", answers={})]
        O.write(self.root, self.index, self.out, "test", rs)
        ref = self.outputs(self.out)
        other = os.path.join(self.tmp, "permute")
        shutil.copytree(self.root, other)
        permute_lines(other)
        O.write(other, self.index, os.path.join(self.tmp, "s2"), "test", list(reversed(rs)))
        self.assertEqual(self.outputs(os.path.join(self.tmp, "s2")), ref)

        class Later(datetime.date):
            @classmethod
            def today(cls):
                return cls(2031, 3, 1)
        with mock.patch("meta.engine.periods.datetime.date", Later):
            O.write(self.root, self.index, os.path.join(self.tmp, "s3"), "test", rs)
        self.assertEqual(self.outputs(os.path.join(self.tmp, "s3")), ref)
        for f in os.listdir(self.out):
            with open(os.path.join(self.out, f), encoding="utf-8") as fh:
                txt = fh.read()
            self.assertNotIn(datetime.date.today().isoformat(), txt)

    def test_5_aucune_donnee_non_reelle_dans_un_fichier_reel(self):
        fake = self.fake_real()
        for ds in ("test", "simulation", "reference"):
            ind = self.ind(self.root, "test")["indicator"]
            forged = dict(ind, scope=dict(ind["scope"], dataset=ds))
            with self.assertRaises(O.OutputRefused, msg=ds):
                O.write(fake, self.index, os.path.join(self.tmp, "r-" + ds), "real", [forged])
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "r-" + ds, "meta-stats.json")))

    def test_5_exclusions_hors_des_effectifs(self):
        O.write(self.root, self.index, self.out, "test")
        exp = self.read("meta-stats-expert.test.json")
        counted = sum(p["participations"] for p in exp["perimetres"])
        self.assertEqual(counted, exp["population"]["entries_counted"])
        self.assertLess(counted, exp["population"]["entries_total"])

    def test_5_melange_de_perimetres_non_ecrit(self):
        """Un refus « mélange » n'a pas de périmètre unique : l'écrivain ne peut pas le rattacher
        (limite : les modules devront l'écrire par périmètre)."""
        prep = self.prep(self.root, "test")
        r = self.ind(self.root, "test", prep=prep, scope_ids=["test" + "|core|test-core-p1|-|1|aucune",
                                                              "test|core|test-core-p1|swiss|1|aucune"])
        self.assertEqual(r["indicator"]["refusal"]["code"], "melange_phases")
        with self.assertRaises(O.OutputRefused) as cm:
            O.write(self.root, self.index, self.out, "test", [r])
        self.assertIn("rattachement impossible", str(cm.exception))

    def test_4_cloisons_relues(self):
        """Le lecteur repère un exploratoire dans le publiable et un publiable dans l'expert."""
        O.write(self.root, self.index, self.out, "test", [self.ind(self.root, "test")])
        pub = self.read("meta-stats.test.json")
        exp = self.read("meta-stats-expert.test.json")
        moved = dict(pub["indicateurs"][0])
        exp2 = dict(exp, indicateurs=[moved])
        self.assertTrue(any("dans le fichier expert" in x for x in RD.check_document(exp2, "expert", "test")))
        bad = dict(moved, status="exploratoire", reliability=None)
        pub2 = dict(pub, indicateurs=[bad])
        self.assertTrue(any("fichier publiable" in x for x in RD.check_document(pub2, "public", "test")))

    def test_3_chaque_refus_du_socle_declenche(self):
        fake = self.fake_real()
        ind = self.ind(self.root, "test")
        cases = {
            "B1": lambda: O.write(self.root, self.index, self.out, "real"),
            "B3": lambda: O.write(self.root, self.index, self.out, "test",
                                  [dict(ind["indicator"], scope=dict(ind["indicator"]["scope"], period_id="x"))]),
            "B4": lambda: O.assemble(fake, self.index, "real", [dict(
                self.ind(fake, "real")["indicator"])]) and (_ for _ in ()).throw(O.OutputRefused(["B4 attendu"])),
            "dossier de sortie": lambda: O.write(self.root, self.index, O.REPO_ROOT, "test"),
            "reference": lambda: O.write(self.root, self.index, self.out, "reference"),
            "regle_non_validee": lambda: O.write(self.root, self.index, self.out, "test", [dict(
                ind["indicator"], id="matchup.ev_observed[A]", module=4)]),
            "mot interdit": lambda: O.write(self.root, self.index, self.out, "test", [dict(
                ind["indicator"], name="Taux garanti")]),
            "en double": lambda: O.write(self.root, self.index, self.out, "test", [ind, ind]),
        }
        for word, fn in cases.items():
            with self.assertRaises(O.OutputRefused, msg=word) as cm:
                fn()
            if word not in ("B4", "mot interdit"):
                self.assertIn(word.split()[0], str(cm.exception), word)
        with mock.patch.object(O, "_b3_rattachement", side_effect=_pass_all):
            forged = dict(ind["indicator"])
            with self.assertRaises(O.OutputRefused) as cm:
                O.write(fake, self.index, os.path.join(self.tmp, "b4"), "real", [forged])
            self.assertIn("B4", str(cm.exception))
        with mock.patch.object(O, "_b3_rattachement", side_effect=_pass_all), \
                mock.patch.object(O, "_b4_jeu", side_effect=_pass_all):
            with self.assertRaises(O.OutputRefused) as cm:
                O.write(fake, self.index, os.path.join(self.tmp, "b5"), "real", [forged])
            self.assertIn("B5", str(cm.exception))

    def test_3_aucun_intervalle_ecrit(self):
        rs = [self.ind(self.root, "test"), self.ind(self.root, "test", iid="meta.share[b]", effectif_minimum=10)]
        O.write(self.root, self.index, self.out, "test", rs)
        for f in ("meta-stats.test.json", "meta-stats-expert.test.json"):
            for i in self.read(f)["indicateurs"]:
                self.assertIsNone(i["interval"])
                self.assertIsNone(i["bounds"])


if __name__ == "__main__":
    unittest.main()
