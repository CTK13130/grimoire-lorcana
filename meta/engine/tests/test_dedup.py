import unittest

from meta.engine.dedup import match_level, name_similarity
from meta.engine.importer import run_import
from meta.engine.review import ReviewError, decide, pending
from meta.engine.tests.helpers import TmpMixin, doc

BASE = {"name": "Tournoi des Lanternes", "date": "2026-12-06", "format": "core", "players": 16,
        "organizer": "Boutique Test", "external_ids": {}}


def T(**k):
    return dict(BASE, **k)


class NiveauxTests(unittest.TestCase):
    def test_certain_meme_identifiant(self):
        a = T(external_ids={"topdeck": "abc"}, name="Autre nom", date="2026-12-07")
        b = T(external_ids={"topdeck": "abc"})
        self.assertEqual(match_level(a, b)[0], "certain")

    def test_certain_identique(self):
        self.assertEqual(match_level(T(), T(name="tournoi des LANTERNES !"))[0], "certain")

    def test_probable(self):
        lvl, score, _ = match_level(T(name="Tournoi Lanternes 2026", date="2026-12-07", players=17), T())
        self.assertEqual(lvl, "probable")
        self.assertGreaterEqual(score, 0.8)

    def test_incertain(self):
        self.assertEqual(match_level(T(date="2026-12-09"), T())[0], "uncertain")             # 3 jours
        self.assertEqual(match_level(T(organizer="Autre Boutique"), T())[0], "uncertain")   # organisateur différent
        self.assertEqual(match_level(T(name="Coupe de Noël"), T())[0], "uncertain")        # même boutique, même jour

    def test_aucune_correspondance(self):
        self.assertIsNone(match_level(T(format="infinity"), T())[0])
        self.assertIsNone(match_level(T(date="2026-12-15"), T())[0])
        self.assertIsNone(match_level(T(players=64), T())[0])
        self.assertIsNone(match_level(T(name="Coupe de Noël", organizer="Autre"), T())[0])

    def test_similarite(self):
        # C1 : un nom fait uniquement de mots génériques ou trop courts n'est jamais une preuve
        self.assertEqual(name_similarity("Disney Lorcana Tournoi X", "x"), 0.0)
        self.assertEqual(name_similarity("Tournoi des Lanternes", "Lanternes"), 1.0)
        self.assertLess(name_similarity("Coupe de Noël", "Tournoi des Lanternes"), 0.55)


class FusionTests(TmpMixin, unittest.TestCase):
    def test_probable_fusionne_et_signale(self):
        run_import(self.store, self.index, doc())
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10",
                         tournament={"name": "Tournoi Lanternes 2026", "date": "2026-12-07", "players": 17}, matches=[]))
        self.assertEqual(rep["counts"]["tournaments_merged"], 1)
        # le tournoi importé est gardé (statut « merged ») pour pouvoir annuler la fusion
        self.assertEqual(len([t for t in self.store.all("tournaments") if t["status"] == "active"]), 1)
        g = self.store.all("merges")[0]
        self.assertEqual((g["level"], g["to_confirm"]), ("probable", True))
        self.assertEqual(rep["counts"]["entries_new"], 0)  # mêmes joueurs : participations réunies
        c = next(c for c in rep["conflicts"] if c["field"] == "tournament.players")
        self.assertEqual((c["kept"], c["incoming"]), (16, 17))
        self.assertTrue(c["dispute_id"])            # C5 : le conflit est devenu une contestation

    def test_incertain_attend_validation(self):
        run_import(self.store, self.index, doc())
        rep = run_import(self.store, self.index, doc(tournament={"date": "2026-12-09"}, collected_at="2026-12-10"))
        self.assertEqual(rep["tournament_status"], "pending_review")
        self.assertEqual(len(pending(self.store)), 1)
        self.assertEqual(len(self.store.all("tournaments")), 2)

    def test_validation_fusion(self):
        run_import(self.store, self.index, doc())
        rep = run_import(self.store, self.index, doc(tournament={"date": "2026-12-09"}, collected_at="2026-12-10",
                         entries=doc()["entries"] + [{"player": "Dan", "rank": 4}]))
        rid = rep["review"]["id"]
        with self.assertRaises(ReviewError):
            decide(self.store, rid, "merge", by="")
        decide(self.store, rid, "merge", by="ctk", now="2026-12-11")
        ts = {t["id"]: t for t in self.store.all("tournaments")}
        merged = ts[rep["tournament_id"]]
        self.assertEqual(merged["status"], "merged")
        target = ts[merged["merged_into"]]
        es = [e for e in self.store.all("entries") if e["tournament_id"] == target["id"] and e["status"] == "active"]
        self.assertEqual(len(es), 4)  # Alice, Bob, Chloé réunis + Dan
        self.assertFalse([e for e in self.store.all("entries") if e["tournament_id"] == merged["id"] and e["status"] == "active"])
        ids = {e["id"] for e in self.store.all("entries")}
        for m in self.store.all("matches"):
            self.assertIn(m["entry_a"], ids)
            self.assertTrue(m["entry_b"] is None or m["entry_b"] in ids)
        self.assertEqual(len(target["sources"]), 2)
        with self.assertRaises(ReviewError):
            decide(self.store, rid, "distinct", by="ctk")

    def test_validation_distinct(self):
        run_import(self.store, self.index, doc())
        rep = run_import(self.store, self.index, doc(tournament={"date": "2026-12-09"}, collected_at="2026-12-10"))
        decide(self.store, rep["review"]["id"], "distinct", by="ctk")
        self.assertEqual(self.store.get("tournaments", rep["tournament_id"])["status"], "active")
        self.assertFalse(pending(self.store))


if __name__ == "__main__":
    unittest.main()
