"""Tests des derniers ajustements de l'étape 1 :
quantités, numéros de ronde, scores contradictoires, confidentialité des imports."""
import hashlib
import json
import os
import re
import unittest

from meta.engine import cli
from meta.engine.importer import ImportError_, merge_match_into, run_import
from meta.engine.review import decide
from meta.engine.store import TABLES, Store, dumps
from meta.engine.tests.helpers import FIX, TmpMixin, doc

NAMES = ("Alice", "Martin", "Bob", "Chloé", "Dan")


def state(store):
    return {n: [dumps(r) for r in store.all(n)] for n in TABLES}


class Base(TmpMixin, unittest.TestCase):
    def prepared(self):
        """Un premier tournoi déjà importé et sauvegardé : l'état à préserver."""
        run_import(self.store, self.index, doc(), now="2026-12-09")
        self.store.save()
        return state(self.store), self.db_text()

    def assertUnchanged(self, before):
        mem, disk = before
        self.assertEqual(state(self.store), mem)
        self.assertEqual(self.db_text(), disk)


# ------------------------------------------------------------------ 1. quantités -------
class QuantiteTests(Base):
    def test_quantite_structuree_valide(self):
        d = doc(entries=[{"player": "Dan", "deck": [{"card_id": "9-32", "qty": 4}, {"name": "Lantern", "qty": 1}]}], matches=[])
        run_import(self.store, self.index, d)
        cards = self.store.all("decklists")[0]["cards"]
        self.assertEqual(cards, [{"card_id": "9-32", "qty": 4, "id_origin": "source", "ckey": "lanterne"},
                                 {"card_id": "9-32", "qty": 1, "id_origin": "resolved", "ckey": "lanterne"}])

    def test_quantite_structuree_refusee_sans_trace(self):
        before = self.prepared()
        for bad in (0, -1, -4, "4", 2.5, True, None, [4]):
            d = doc(collected_at="2026-12-11", tournament={"name": "Autre tournoi", "date": "2026-12-20"}, matches=[],
                    entries=[{"player": "Dan", "deck": "4 Lanterne"},                      # déjà préparé…
                             {"player": "Eve", "deck": [{"card_id": "9-32", "qty": 4}, {"card_id": "1-1", "qty": bad}]}])
            with self.assertRaises(ImportError_, msg=repr(bad)) as cm:
                run_import(self.store, self.index, d)
            self.assertIn("quantité invalide", str(cm.exception))
            self.assertUnchanged(before)

    def test_quantite_texte_refusee_sans_trace(self):
        before = self.prepared()
        for line in ("0 Lanterne", "-1 Lanterne", "Lanterne x0", "Lanterne x -2"):
            d = doc(collected_at="2026-12-11", tournament={"name": "Autre tournoi", "date": "2026-12-20"}, matches=[],
                    entries=[{"player": "Dan", "deck": "4 Lanterne"}, {"player": "Eve", "deck": "4 Lanterne\n" + line}])
            with self.assertRaises(ImportError_, msg=line):
                run_import(self.store, self.index, d)
            self.assertUnchanged(before)

    def test_puce_de_liste_acceptee(self):
        d = doc(entries=[{"player": "Dan", "deck": "- 4 Lanterne\n* 2x Lantern"}], matches=[])
        run_import(self.store, self.index, d)
        self.assertEqual(self.store.all("decklists")[0]["cards"], [{"card_id": "9-32", "qty": 6, "id_origin": "resolved", "ckey": "lanterne"}])


# ----------------------------------------------------------------- 2. rondes -----------
class RondeTests(Base):
    def test_ronde_valide(self):
        run_import(self.store, self.index, doc(tournament={"structure": {"rounds": 8, "best_of": 3, "top_cut": 4}},
                                               matches=[{"round": 7, "a": "Alice Martin", "b": "Bob", "result": "win"}]))
        self.assertEqual(self.store.all("matches")[0]["round"], 7)

    def test_ronde_refusee_sans_trace(self):
        before = self.prepared()
        missing = object()
        for bad in (missing, None, 0, -1, "1", "R1", 1.5, True, [1]):
            m = {"a": "Alice Martin", "b": "Bob", "result": "win"}
            if bad is not missing:
                m["round"] = bad
            d = doc(collected_at="2026-12-11", tournament={"name": "Autre tournoi", "date": "2026-12-20"},
                    matches=[{"round": 1, "a": "Bob", "b": "Chloé", "result": "win"}, m])   # 1er match déjà préparé
            with self.assertRaises(ImportError_, msg=repr(bad)) as cm:
                run_import(self.store, self.index, d)
            self.assertIn("numéro de ronde invalide", str(cm.exception))
            self.assertUnchanged(before)


# ------------------------------------------------------------ 3. scores --------------
def M(outcome="played", winner="a", games=None):
    return {"id": "m_x", "outcome": outcome, "winner": winner, "games": games, "sources": [{"s": 1}]}


class ScoreTests(unittest.TestCase):
    G21 = {"a": 2, "b": 1, "draws": 0}
    G20 = {"a": 2, "b": 0, "draws": 0}

    def test_scores_identiques(self):
        dup, conf = M(games=self.G21), []
        self.assertIsNone(merge_match_into(dup, "played", "a", dict(self.G21), [{"s": 2}], conf, "test"))
        self.assertEqual((dup["games"], conf), (self.G21, []))
        self.assertEqual(dup["sources"], [{"s": 1}, {"s": 2}])

    def test_score_absent_complete(self):
        dup, conf = M(games=None), []
        self.assertIsNone(merge_match_into(dup, "played", "a", self.G21, [{"s": 2}], conf, "test"))
        self.assertEqual((dup["games"], conf), (self.G21, []))

    def test_score_entrant_absent_garde_l_existant(self):
        dup, conf = M(games=self.G21), []
        self.assertIsNone(merge_match_into(dup, "played", "a", None, [{"s": 2}], conf, "test"))
        self.assertEqual((dup["games"], conf), (self.G21, []))

    def test_scores_differents_meme_resultat(self):
        dup, conf = M(games=self.G21), []
        self.assertEqual(merge_match_into(dup, "played", "a", self.G20, [{"s": 2}], conf, "test"), "conflict")
        self.assertEqual(dup["games"], self.G21)                       # pas de remplacement silencieux
        self.assertEqual(conf, [{"field": "match.games", "match": "m_x", "origin": "test",
                                 "kept": self.G21, "incoming": self.G20}])
        self.assertEqual(dup["sources"], [{"s": 1}, {"s": 2}])          # sources conservées

    def test_resultats_generaux_contradictoires(self):
        dup, conf = M(games=self.G21), []
        lost = {"a": 1, "b": 2, "draws": 0}
        self.assertEqual(merge_match_into(dup, "played", "b", lost, [{"s": 2}], conf, "test"), "conflict")
        self.assertEqual((dup["winner"], dup["games"]), ("a", self.G21))
        self.assertEqual(conf[0]["field"], "match.result")
        self.assertEqual(conf[0]["kept"], {"outcome": "played", "winner": "a", "games": self.G21})
        self.assertEqual(conf[0]["incoming"], {"outcome": "played", "winner": "b", "games": lost})


class ScoreImportTests(Base):
    def test_scores_differents_a_l_import_journalises(self):
        run_import(self.store, self.index, doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "games": [2, 1]}]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", entries=[],
                         matches=[{"round": 1, "a": "Bob", "b": "Alice Martin", "result": "loss", "games": [0, 2]}]))
        c = rep["conflicts"][0]
        self.assertEqual(c["field"], "match.games")
        self.assertEqual(sorted(c["kept"].values()), [0, 1, 2])
        self.assertEqual(sorted(c["incoming"].values()), [0, 0, 2])
        self.assertIn(c, self.store.get("import_runs", rep["run_id"])["conflicts"])
        active_m = [m for m in self.store.all("matches") if m["status"] == "active"]   # l'ordre des id ne compte pas
        self.assertEqual(len(active_m), 1)
        self.assertEqual(sorted(active_m[0]["games"].values()), [0, 1, 2])

    def test_scores_differents_a_la_fusion_journalises(self):
        run_import(self.store, self.index, doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "games": [2, 1]}]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament={"date": "2026-12-09"},
                         matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "games": [2, 0]}]))
        r = decide(self.store, rep["review"]["id"], "merge", by="ctk")
        # P5 : les dates des deux sources (06 et 09) diffèrent aussi -> contestation tournament.date
        self.assertEqual([c["field"] for c in r["conflicts"]], ["match.games", "tournament.date"])
        self.assertIn(r["conflicts"][0], self.store.get("merges", r["merge_id"])["conflicts"])


# ------------------------------------------------------- 4. confidentialité ----------
class ConfidentialiteTests(Base):
    def test_import_runs_sans_nom_de_fichier(self):
        d = doc()
        rep = run_import(self.store, self.index, d, file_name="/home/x/tournoi_Alice_Martin_Bob.json")
        run = self.store.get("import_runs", rep["run_id"])
        self.assertNotIn("file", run)
        canon = json.dumps(d, ensure_ascii=False, sort_keys=True)
        self.assertEqual(run["input_sha256"], hashlib.sha256(canon.encode()).hexdigest())
        self.assertTrue(re.fullmatch(r"r_[0-9a-f]{12}", run["id"]))

    def test_cli_ne_stocke_pas_le_nom_de_fichier(self):
        p = os.path.join(self.tmp, "Alice Martin - tournoi.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(doc(), fh)
        self.store.save()
        self.assertEqual(cli.main(["--db", self.store.root, "import", p, "--cards", os.path.join(FIX, "cards.json")]), 0)
        txt = ""
        for f in sorted(os.listdir(self.store.root)):
            with open(os.path.join(self.store.root, f), encoding="utf-8") as fh:
                txt += fh.read()
        self.assertNotIn("tournoi.json", txt)
        for nm in NAMES:
            self.assertNotIn(nm.lower(), txt.lower())

    def test_aucun_nom_dans_enregistrements_et_journaux(self):
        run_import(self.store, self.index, doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "games": [2, 1]}]))
        run_import(self.store, self.index, doc(collected_at="2026-12-10", entries=[{"player": "Bob", "rank": 3, "record": "1-3"}],
                   matches=[{"round": 1, "a": "Bob", "b": "Alice Martin", "result": "win"}]))           # conflits
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-11", tournament={"date": "2026-12-09"},
                         entries=[{"player": "Dan", "rank": 4, "deck": "2 Inconnue"}, {"player": "Chloé", "rank": 1}],
                         matches=[{"round": 2, "a": "Dan", "b": "Chloé", "result": "loss", "reason": "forfeit"}]))
        decide(self.store, rep["review"]["id"], "merge", by="ctk", note="fusion de test")
        self.assertTrue(self.store.all("merges") and self.store.all("import_runs") and self.store.all("unresolved"))
        txt = self.db_text().lower()
        for nm in NAMES:
            self.assertNotIn(nm.lower(), txt, nm)

    def test_messages_d_erreur_sans_nom(self):
        before = state(self.store)
        cases = [
            {"entries": [{"player": "Alice Martin", "record": "beaucoup"}], "matches": []},
            {"entries": [{"player": "Alice Martin", "rank": 0}], "matches": []},
            {"entries": [{"player": "Alice Martin", "deck": [{"card_id": "9-32", "qty": 0}]}], "matches": []},
            {"entries": [{"player": "Alice Martin", "deck": "0 Lanterne"}], "matches": []},
            {"matches": [{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "victoire"}]},
            {"matches": [{"round": 0, "a": "Alice Martin", "b": "Bob", "result": "win"}]},
            {"matches": [{"round": 1, "a": "Bob", "b": "Bob", "result": "win"}]},
            {"matches": [{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "phase": "finale"}]},
            {"matches": [{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "games": [0, 2]}]},
            {"matches": [{"round": 1, "a": "Alice Martin", "result": "win"}]},
        ]
        for over in cases:
            with self.assertRaises(ValueError) as cm:
                run_import(self.store, self.index, doc(**over))
            for nm in NAMES:
                self.assertNotIn(nm, str(cm.exception), (over, str(cm.exception)))
        self.assertEqual(state(self.store), before)   # aucune erreur n'a laissé de trace


if __name__ == "__main__":
    unittest.main()
