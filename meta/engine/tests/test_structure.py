"""P5 : divergences entre sources sur la date et la structure d'un tournoi.

Aucune valeur n'est perdue ni choisie automatiquement : une valeur absente est complétée
(journalisée, annulable), une valeur différente devient une contestation, et le tournoi est exclu
de la population tant qu'une contestation sur la date, le nombre de joueurs ou la structure est
ouverte. Les périodes utilisées ici sont fictives (jeu « test »).
"""
import json
import unittest

from meta.engine.disputes import resolve
from meta.engine.importer import ImportError_, run_import
from meta.engine.integrity import check
from meta.engine.merge import MergeError, UnmergeRefused, merge_tournaments, unmerge
from meta.engine.population import population
from meta.engine.review import decide
from meta.engine.tests.helpers import TmpMixin, doc

A, B, C = "Alice Martin", "Bob", "Chloé"


def struct(**kw):
    s = {"rounds": 6, "best_of": 3, "top_cut": 4}
    s.update(kw)
    return {k: v for k, v in s.items() if v is not None}


def state(store):
    return json.dumps(store.t, sort_keys=True)


class Base(TmpMixin, unittest.TestCase):
    def two_sources(self, first=None, second=None, first_matches=None, second_matches=None):
        run_import(self.store, self.index, doc(tournament=first or {}, matches=first_matches or []))
        return run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament=second or {},
                                                      matches=second_matches or []))

    def target(self):
        ts = [t for t in self.store.all("tournaments") if t["status"] == "active"]
        self.assertEqual(len(ts), 1)
        return ts[0]

    def open_disputes(self, field):
        return [d for d in self.store.all("disputes") if d["field"] == field and d["status"] == "open"]

    def entry_reasons(self):
        return {r for s in population(self.store, dataset="test")["entries"].values() for r in s["reasons"]}

    def active_entries(self, pop):
        """Statuts des participations actives (les participations absorbées sont écartées par nature)."""
        return [s for s in pop["entries"].values() if "inactive" not in s["reasons"]]


class DivergencesTests(Base):
    def test_rondes_differentes_contestation_et_exclusion(self):
        rep = self.two_sources({"structure": struct(rounds=5)}, {"structure": struct(rounds=6)},
                               second_matches=[{"round": 6, "a": A, "b": B, "result": "win"}])
        self.assertIsNotNone(rep["merge_id"])
        t = self.target()
        self.assertEqual(t["structure"]["rounds"], 5)                       # valeur existante conservée
        [d] = self.open_disputes("tournament.structure.rounds")
        self.assertEqual((d["kept"], d["incoming"]), (5, 6))                # valeur entrante gardée
        self.assertIn(d["id"], t["disputes"])
        self.assertIn("tournament_contested", self.entry_reasons())
        pop = population(self.store, dataset="test")
        self.assertEqual(sum(s["counted"] for s in pop["matches"].values()), 0)
        self.assertEqual(check(self.store, self.index), [])                 # ronde 6 admise (valeur contestée)
        with self.assertRaises(ImportError_) as cm:                         # ronde 7 : au-delà des deux valeurs
            run_import(self.store, self.index, doc(collected_at="2026-12-11", tournament={"structure": struct(rounds=6)},
                                                   matches=[{"round": 7, "a": A, "b": C, "result": "win"}]))
        self.assertIn("ronde 7", str(cm.exception))

    def test_top_cut_et_bo_du_top_cut(self):
        self.two_sources({"structure": struct(top_cut=8, best_of_top=1)},
                         {"structure": struct(top_cut=0, best_of_top=3)},
                         second_matches=[{"round": 1, "phase": "top", "a": A, "b": B, "result": "win", "games": [2, 1]}])
        top = self.open_disputes("tournament.structure.top_cut")
        bo = self.open_disputes("tournament.structure.best_of_top")
        self.assertEqual([(d["kept"], d["incoming"]) for d in top], [(8, 0)])
        self.assertEqual([(d["kept"], d["incoming"]) for d in bo], [(1, 3)])
        self.assertEqual(check(self.store, self.index), [])                 # 2-1 admis : BO3 en désaccord
        self.assertIn("tournament_contested", self.entry_reasons())

    def test_valeur_connue_d_une_seule_source_completee_et_annulable(self):
        rep = self.two_sources({"structure": struct(top_cut=None)}, {"structure": struct(top_cut=8)})
        t = self.target()
        self.assertEqual(t["structure"]["top_cut"], 8)
        self.assertEqual(self.open_disputes("tournament.structure.top_cut"), [])
        g = self.store.get("merges", rep["merge_id"])
        self.assertNotIn("top_cut", g["target_before"]["structure"])
        self.assertEqual(g["target_after"]["structure"]["top_cut"], 8)
        unmerge(self.store, rep["merge_id"], by="ctk", reason="test", integrity=check)
        self.assertNotIn("top_cut", self.store.get("tournaments", t["id"])["structure"])

    def test_dates_differentes(self):
        rep = self.two_sources({}, {"date": "2026-12-07"})                   # un jour d'écart : fusion « probable »
        self.assertIsNotNone(rep["merge_id"])
        t = self.target()
        self.assertEqual(t["date"], "2026-12-06")
        [d] = self.open_disputes("tournament.date")
        self.assertEqual((d["kept"], d["incoming"]), ("2026-12-06", "2026-12-07"))
        self.assertIn("tournament_contested", self.entry_reasons())
        # nouvelle période fictive le 2026-12-07 : la résolution « incoming » change la période, rien d'autre
        self.store.put("periods", {"id": "test-core-p2", "format": "core", "start": "2026-12-07", "kind": "other",
                                   "label": "Période fictive 2", "source_url": "https://example.test/p2",
                                   "source_checked_at": "2026-12-08", "checked_by": "tests", "note": None})
        snap = json.dumps({k: self.store.t[k] for k in ("entries", "matches")}, sort_keys=True)
        resolve(self.store, d["id"], "incoming", by="ctk")
        self.assertEqual(self.store.get("tournaments", t["id"])["date"], "2026-12-07")
        pop = population(self.store, dataset="test")
        act = self.active_entries(pop)
        self.assertTrue(act)
        self.assertEqual({s["period_id"] for s in act}, {"test-core-p2"})
        self.assertTrue(all(s["counted"] for s in act))
        self.assertEqual(json.dumps({k: self.store.t[k] for k in ("entries", "matches")}, sort_keys=True), snap)

    def test_pays_conteste_signale_sans_exclusion(self):
        rep = self.two_sources({"country": "FR"}, {"country": "BE"})       # pays différents : validation manuelle
        decide(self.store, rep["review"]["id"], "merge", by="ctk")
        self.assertEqual(len(self.open_disputes("tournament.country")), 1)
        act = self.active_entries(population(self.store, dataset="test"))
        self.assertTrue(act)
        self.assertTrue(all(s["counted"] for s in act))
        self.assertTrue(all("tournament_flagged" in s["flags"] for s in act))

    def test_politique_qui_garde_les_contestations(self):
        self.two_sources({"structure": struct(rounds=5)}, {"structure": struct(rounds=6)})
        act = self.active_entries(population(self.store, dataset="test", policy={"exclude_contested": False}))
        self.assertTrue(act)
        self.assertTrue(all(s["counted"] and "tournament_contested" in s["flags"] for s in act))

    def test_noms_differents_listes_sans_contestation(self):
        rep = run_import(self.store, self.index, doc(tournament={"name": "Challenge de Noël Boutique Test"}))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10",
                                                     tournament={"name": "Challenge Noël Boutique Test"}))
        self.assertIsNotNone(rep["merge_id"])
        g = self.store.get("merges", rep["merge_id"])
        self.assertEqual(sorted(g["name_variants"]), ["Challenge Noël Boutique Test", "Challenge de Noël Boutique Test"])
        self.assertEqual(self.open_disputes("tournament.name"), [])


class AnnulationTests(Base):
    def test_annulation_restaure_date_et_structure(self):
        before_t = None
        run_import(self.store, self.index, doc(tournament={"structure": struct(rounds=5, top_cut=None)}, matches=[]))
        before_t = json.loads(json.dumps(self.store.all("tournaments")[0]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                                                     tournament={"date": "2026-12-07", "structure": struct(rounds=6, top_cut=8)}))
        t = self.target()
        self.assertEqual(t["structure"]["top_cut"], 8)
        self.assertEqual(len(t["disputes"]), 2)                              # date et rondes
        unmerge(self.store, rep["merge_id"], by="ctk", reason="sources mal rapprochées", integrity=check)
        t = self.store.get("tournaments", t["id"])
        for k in ("date", "structure", "players", "country", "organizer"):
            self.assertEqual(t.get(k), before_t.get(k), k)
        self.assertNotIn("disputes", t)                                      # état exact d'avant la fusion
        self.assertTrue(all(d["status"] == "cancelled" for d in self.store.all("disputes")))
        pop = population(self.store, dataset="test")
        self.assertNotIn("tournament_contested", {r for s in pop["entries"].values() for r in s["reasons"]})
        self.assertEqual(check(self.store, self.index), [])

    def test_annulation_refusee_si_la_structure_a_change(self):
        rep = self.two_sources({"structure": struct(top_cut=None)}, {"structure": struct(top_cut=8)})
        t = self.target()
        t["structure"]["top_cut"] = 16                                       # modifié à la main depuis
        with self.assertRaises(UnmergeRefused) as cm:
            unmerge(self.store, rep["merge_id"], by="ctk", reason="test")
        self.assertTrue(any("structure.top_cut" in p for p in cm.exception.problems))


class ImportEtFusionTests(Base):
    def test_structure_invalide_refusee(self):
        for bad in (struct(top_cut="8"), struct(top_cut=-1), struct(top_cut=True), dict(struct(), swiss_rounds=5)):
            before = state(self.store)
            with self.assertRaises(ImportError_):
                run_import(self.store, self.index, doc(tournament={"structure": bad}))
            self.assertEqual(state(self.store), before)
        rep = run_import(self.store, self.index, doc(tournament={"structure": struct(top_cut=0)}))
        self.assertEqual(rep["status"], "imported")

    def test_fusion_refusee_entre_formats(self):
        run_import(self.store, self.index, doc())
        run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament={"format": "infinity"}))
        a, b = sorted(self.store.all("tournaments"), key=lambda t: t["format"])
        before = state(self.store)
        with self.assertRaises(MergeError):
            merge_tournaments(self.store, b["id"], a["id"], level="certain", score=1.0, reasons=[], by="test")
        self.assertEqual(state(self.store), before)


if __name__ == "__main__":
    unittest.main()
