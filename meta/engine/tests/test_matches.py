import unittest

from meta.engine import matches as M
from meta.engine.importer import run_import
from meta.engine.tests.helpers import TmpMixin, doc


class NormalisationTests(unittest.TestCase):
    def test_tous_les_resultats(self):
        self.assertEqual(M.normalize("win"), ("played", "a"))
        self.assertEqual(M.normalize("loss"), ("played", "b"))
        self.assertEqual(M.normalize("draw", "played"), ("played", "draw"))   # format 2 : type de nul obligatoire
        self.assertEqual(M.normalize("loss", "abandon"), ("concession", "b"))
        self.assertEqual(M.normalize("win", "abandon"), ("concession", "a"))
        self.assertEqual(M.normalize("loss", "forfeit"), ("forfeit", "b"))
        self.assertEqual(M.normalize("unknown"), ("unknown", None))
        self.assertEqual(M.normalize(None), ("unknown", None))
        self.assertEqual(M.normalize("bye", has_b=False), ("bye", "a"))

    def test_combinaisons_invalides(self):
        for args in (("victoire",), ("draw", "abandon"), ("win", "retard")):
            with self.assertRaises(M.MatchError):
                M.normalize(*args)
        with self.assertRaises(M.MatchError):
            M.normalize("bye", has_b=True)
        with self.assertRaises(M.MatchError):
            M.normalize("win", has_b=False)

    def test_manches(self):
        self.assertEqual(M.validate_games([2, 1], "a", "played"), {"a": 2, "b": 1, "draws": 0})
        self.assertEqual(M.validate_games([1, 1, 1], "draw", "played"), {"a": 1, "b": 1, "draws": 1})
        with self.assertRaises(M.MatchError):
            M.validate_games([1, 2], "a", "played")
        self.assertEqual(M.validate_games([0, 1], "a", "concession"), {"a": 0, "b": 1, "draws": 0})


class StockageTests(TmpMixin, unittest.TestCase):
    def test_matchs_importes(self):
        run_import(self.store, self.index, doc())
        rank = {e["id"]: e["rank"] for e in self.store.all("entries")}
        got = sorted(((m["round"], rank[m["entry_a"]], rank.get(m["entry_b"]), m["outcome"],
                       {"a": rank[m["entry_a"]], "b": rank.get(m["entry_b"])}.get(m["winner"], m["winner"]))
                      for m in self.store.all("matches")), key=lambda x: x[0])
        # (ronde, joueurs, issue, vainqueur exprimé par le rang)
        self.assertEqual([(r, o, w) for r, _, _, o, w in got],
                         [(1, "played", 1), (2, "concession", 2), (3, "played", "draw"), (4, "bye", 1)])
        bye = next(m for m in self.store.all("matches") if m["outcome"] == "bye")
        self.assertIsNone(bye["entry_b"])

    def test_doublon_et_resultat_inconnu_complete(self):
        d1 = doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "unknown"}])
        run_import(self.store, self.index, d1)
        d2 = doc(collected_at="2026-12-09", entries=[],
                 matches=[{"round": 1, "a": "Bob", "b": "Alice Martin", "result": "loss"}])  # même match, vu par Bob
        rep = run_import(self.store, self.index, d2)
        self.assertEqual(rep["counts"]["matches_duplicate"], 1)
        ms = [m for m in self.store.all("matches") if m["status"] == "active"]
        self.assertEqual(len(ms), 1)
        alice = next(e for e in self.store.all("entries") if e["rank"] == 1)
        winner_entry = ms[0]["entry_a"] if ms[0]["winner"] == "a" else ms[0]["entry_b"]
        self.assertEqual((ms[0]["outcome"], winner_entry), ("played", alice["id"]))

    def test_resultat_contradictoire_journalise(self):
        run_import(self.store, self.index, doc())
        d2 = doc(collected_at="2026-12-09", entries=[],
                 matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "loss"}])
        rep = run_import(self.store, self.index, d2)
        self.assertEqual(rep["conflicts"][0]["field"], "match.result")


if __name__ == "__main__":
    unittest.main()
