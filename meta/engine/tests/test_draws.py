"""Étape 0 : nul joué, nul volontaire, nul non précisé et pénalité."""
import unittest

from meta.engine import matches as M
from meta.engine.disputes import resolve
from meta.engine.importer import run_import
from meta.engine.merge import unmerge
from meta.engine.review import decide
from meta.engine.integrity import check
from meta.engine.population import population
from meta.engine.tests.helpers import TmpMixin, doc

A, B = "Alice Martin", "Bob"


def one(result, reason=None, **kw):
    m = {"round": 1, "a": A, "b": B, "result": result}
    if reason is not None:
        m["reason"] = reason
    m.update(kw)
    return [m]


class NormalisationTests(unittest.TestCase):
    def test_types_de_nuls(self):
        self.assertEqual(M.normalize("draw", "played"), ("played", "draw"))
        self.assertEqual(M.normalize("draw", "intentional"), ("intentional_draw", "draw"))
        self.assertEqual(M.normalize("draw", None, draws_distinguished=False), ("draw_unspecified", "draw"))
        self.assertEqual(M.normalize("loss", "penalty"), ("penalty", "b"))
        self.assertEqual(M.normalize("win", "penalty"), ("penalty", "a"))

    def test_rien_n_est_devine(self):
        bad = [("draw", None, True), ("draw", "played", False), ("draw", "intentional", False),
               ("draw", "abandon", True), ("win", "intentional", True), ("bye", "penalty", True),
               ("unknown", "intentional", True)]
        for result, reason, dist in bad:
            with self.assertRaises(M.MatchError, msg=(result, reason, dist)):
                M.normalize(result, reason, has_b=result != "bye", draws_distinguished=dist)


class PopulationTests(TmpMixin, unittest.TestCase):
    def status(self, matches, **over):
        run_import(self.store, self.index, doc(matches=matches, **over))
        m = self.store.all("matches")[0]
        return m, population(self.store, dataset="test")["matches"][m["id"]]

    def test_nul_joue_compte_et_marque(self):
        m, st = self.status(one("draw", "played"))
        self.assertEqual((m["outcome"], m["winner"]), ("played", "draw"))
        self.assertTrue(st["counted"])
        self.assertEqual(st["flags"], ["draw_played"])

    def test_nul_volontaire_exclu(self):
        m, st = self.status(one("draw", "intentional"))
        self.assertEqual(m["outcome"], "intentional_draw")
        self.assertEqual(st["reasons"], ["intentional_draw"])

    def test_nul_non_precise_exclu(self):
        m, st = self.status(one("draw"), draws_distinguished=False)
        self.assertEqual(m["outcome"], "draw_unspecified")
        self.assertEqual(st["reasons"], ["draw_unspecified"])
        self.assertIs(self.store.all("tournaments")[0]["sources"][0]["draws_distinguished"], False)

    def test_penalite_exclue(self):
        m, st = self.status(one("loss", "penalty"))
        self.assertEqual(m["outcome"], "penalty")
        self.assertEqual(st["reasons"], ["penalty"])
        self.assertEqual(check(self.store, self.index), [])

    def test_integrite_nul_precise_sans_source_qui_distingue(self):
        run_import(self.store, self.index, doc(matches=one("draw"), draws_distinguished=False))
        m = self.store.all("matches")[0]
        m["outcome"] = "played"                                   # forcé à la main
        self.assertTrue(any("sans source qui distingue" in e for e in check(self.store, self.index)))
        m["outcome"] = "intentional_draw"
        m["winner"] = "a"
        errs = check(self.store, self.index)
        self.assertTrue(any("sans nul" in e for e in errs))


class DeuxSourcesTests(TmpMixin, unittest.TestCase):
    def match(self):
        ms = [m for m in self.store.all("matches") if m["status"] == "active"]
        self.assertEqual(len(ms), 1)
        return ms[0]

    def test_non_precise_complete_par_une_source_precise(self):
        run_import(self.store, self.index, doc(matches=one("draw"), draws_distinguished=False))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=one("draw", "played")))
        self.assertEqual(rep["conflicts"], [])
        m = self.match()
        self.assertEqual(m["outcome"], "played")
        self.assertEqual(len(m["sources"]), 2)
        self.assertEqual(check(self.store, self.index), [])

    def test_source_non_precise_n_efface_pas_un_nul_precise(self):
        run_import(self.store, self.index, doc(matches=one("draw", "intentional")))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=one("draw"),
                                                     draws_distinguished=False))
        self.assertEqual(rep["conflicts"], [])
        self.assertEqual(self.match()["outcome"], "intentional_draw")

    def test_joue_contre_volontaire_reste_conteste(self):
        run_import(self.store, self.index, doc(matches=one("draw", "played")))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=one("draw", "intentional")))
        conf = [c for c in rep["conflicts"] if c["field"] == "match.result"]
        self.assertEqual(len(conf), 1)
        m = self.match()
        self.assertEqual(m["outcome"], "played")                  # valeur existante conservée
        self.assertTrue(m.get("disputes"))                        # contestation ouverte, jamais tranchée seule
        d = self.store.get("disputes", m["disputes"][0])
        self.assertEqual(d["status"], "open")
        st = population(self.store, dataset="test")["matches"][m["id"]]
        self.assertIn("contested", st["reasons"])
        self.assertEqual(check(self.store, self.index), [])


    def _conflit_joue_volontaire(self):
        run_import(self.store, self.index, doc(matches=one("draw", "played")))
        run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=one("draw", "intentional")))
        m = self.match()
        return m, m["disputes"][0]

    def test_resolution_keep_et_incoming(self):
        m, did = self._conflit_joue_volontaire()
        resolve(self.store, did, "incoming", by="ctk", note="feuille de match vérifiée")
        self.assertEqual(self.match()["outcome"], "intentional_draw")
        st = population(self.store, dataset="test")["matches"][m["id"]]
        self.assertEqual(st["reasons"], ["intentional_draw"])
        self.assertEqual(self.store.get("disputes", did)["status"], "resolved")
        self.assertEqual(check(self.store, self.index), [])

    def test_resolution_keep(self):
        m, did = self._conflit_joue_volontaire()
        resolve(self.store, did, "keep", by="ctk")
        self.assertEqual(self.match()["outcome"], "played")
        st = population(self.store, dataset="test")["matches"][m["id"]]
        self.assertTrue(st["counted"])
        self.assertEqual(st["flags"], ["draw_played"])

    def test_annuler_une_fusion_rend_le_nul_non_precise(self):
        run_import(self.store, self.index, doc(matches=one("draw"), draws_distinguished=False), now="2026-12-09")
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament={"date": "2026-12-09"},
                                                     matches=one("draw", "played")), now="2026-12-10")
        r = decide(self.store, rep["review"]["id"], "merge", by="ctk", now="2026-12-11")
        self.assertEqual(self.match()["outcome"], "played")          # complété par la fusion
        unmerge(self.store, r["merge_id"], by="ctk", reason="test", integrity=check)
        first = next(t for t in self.store.all("tournaments") if t["date"] == "2026-12-06")
        ms = [x for x in self.store.all("matches") if x["tournament_id"] == first["id"] and x["status"] == "active"]
        self.assertEqual([x["outcome"] for x in ms], ["draw_unspecified"])   # état d'avant la fusion
        self.assertEqual(check(self.store, self.index), [])


if __name__ == "__main__":
    unittest.main()
