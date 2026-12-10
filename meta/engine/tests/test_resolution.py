"""Correction 3 : résolution manuelle des contestations.

Une valeur saisie à la main est validée selon le champ et exige une note ; « keep » et
« incoming » reprennent une valeur d'une source et n'exigent pas de note. Auteur, décision, date
et note sont tracés. Une résolution qui introduirait une erreur d'intégrité est refusée et
entièrement annulée.
"""
import json
import os
import tempfile
import unittest

from meta.engine import cli
from meta.engine.disputes import DisputeError, resolve
from meta.engine.importer import run_import
from meta.engine.integrity import check
from meta.engine.population import population
from meta.engine.tests.helpers import FIX, TmpMixin, doc

A, B = "Alice Martin", "Bob"


def state(store):
    return json.dumps(store.t, sort_keys=True)


def files_of(root):
    out = {}
    for f in sorted(os.listdir(root)):
        with open(os.path.join(root, f), encoding="utf-8") as fh:
            out[f] = fh.read()
    return out


class Base(TmpMixin, unittest.TestCase):
    def dispute(self, field):
        ds = [d for d in self.store.all("disputes") if d["field"] == field and d["status"] == "open"]
        self.assertEqual(len(ds), 1, field)
        return ds[0]

    def match_conflict(self, first, second, **over2):
        run_import(self.store, self.index, doc(matches=[dict({"round": 1, "a": A, "b": B}, **first)], **over2))
        run_import(self.store, self.index, doc(collected_at="2026-12-10",
                                               matches=[dict({"round": 1, "a": A, "b": B}, **second)], **over2))
        return self.dispute("match.result")

    def entry_conflict(self):
        run_import(self.store, self.index, doc(matches=[]))
        run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                                               entries=[{"player": A, "rank": 2, "record": "3-1"}]))
        return self.dispute("entry.rank"), self.dispute("entry.record")

    def assertRefused(self, did, decision, value=None, note="vérifié auprès de l'organisateur", contains=None):
        before = state(self.store)
        with self.assertRaises(DisputeError) as cm:
            resolve(self.store, did, decision, by="ctk", value=value, note=note)
        self.assertEqual(state(self.store), before)                  # rien n'a changé
        if contains:
            self.assertIn(contains, str(cm.exception))


class NoteEtTraceTests(Base):
    def test_note_obligatoire_pour_une_valeur_saisie(self):
        rank, record = self.entry_conflict()
        for note in (None, "", "   "):
            self.assertRefused(rank["id"], "value", value=3, note=note, contains="note")
        resolve(self.store, rank["id"], "value", by="ctk", value=3, note="classement officiel publié")
        d = self.store.get("disputes", rank["id"])
        self.assertEqual(d["resolution"]["decision"], "value")
        self.assertEqual((d["resolution"]["by"], d["resolution"]["note"], d["resolution"]["applied"]),
                         ("ctk", "classement officiel publié", 3))
        self.assertTrue(d["resolution"]["at"])
        self.assertEqual(d["history"][-1]["event"], "resolved")

    def test_keep_et_incoming_sans_note(self):
        rank, record = self.entry_conflict()
        resolve(self.store, rank["id"], "keep", by="ctk")
        resolve(self.store, record["id"], "incoming", by="ctk")
        for did, dec in ((rank["id"], "keep"), (record["id"], "incoming")):
            res = self.store.get("disputes", did)["resolution"]
            self.assertEqual((res["decision"], res["by"]), (dec, "ctk"))
        with self.assertRaises(DisputeError):
            resolve(self.store, rank["id"], "keep", by="ctk")         # déjà tranchée
        self.assertEqual(check(self.store, self.index), [])

    def test_auteur_obligatoire(self):
        rank, _ = self.entry_conflict()
        for by in (None, ""):
            with self.assertRaises(DisputeError):
                resolve(self.store, rank["id"], "keep", by=by)


class ValeursTests(Base):
    def test_valeurs_de_participation(self):
        rank, record = self.entry_conflict()
        for bad in (0, -1, "2", True, 2.0):
            self.assertRefused(rank["id"], "value", value=bad)
        for bad in ({"w": 3, "l": 1}, {"w": -1, "l": 0, "d": 0}, {"w": 3, "l": 1, "d": 0, "x": 1}, "3-1", [3, 1, 0]):
            self.assertRefused(record["id"], "value", value=bad)
        resolve(self.store, record["id"], "value", by="ctk", value={"w": 3, "l": 1, "d": 0}, note="feuille de score")

    def test_valeurs_de_resultat(self):
        d = self.match_conflict({"result": "win"}, {"result": "loss"})
        bads = [
            {"outcome": "victoire", "winner": "a"},                         # issue inconnue
            {"outcome": "played", "winner": None},                          # vainqueur incohérent
            {"outcome": "unknown", "winner": "a"},
            {"outcome": "intentional_draw", "winner": "a"},
            {"outcome": "bye", "winner": "a"},                              # exemption avec adversaire
            {"outcome": "played", "winner": "draw", "games": [2, 2]},       # 2-2 impossible en BO3
            {"outcome": "played", "winner": "a", "games": [3, 0]},
            {"outcome": "played", "winner": "a", "games": [1, 2]},          # manches contre le résultat
            {"outcome": "played", "winner": "a", "extra": 1},
            "a",
        ]
        for v in bads:
            self.assertRefused(d["id"], "value", value=v)
        resolve(self.store, d["id"], "value", by="ctk", value={"outcome": "played", "winner": "a", "games": [2, 1]},
                note="feuille de match signée")
        m = next(x for x in self.store.all("matches") if x["status"] == "active")
        self.assertEqual((m["outcome"], m["winner"], m["games"]), ("played", "a", {"a": 2, "b": 1, "draws": 0}))
        self.assertEqual(check(self.store, self.index), [])

    def test_valeurs_de_tournoi(self):
        run_import(self.store, self.index, doc(tournament={"players": 16, "structure": {"rounds": 6, "best_of": 3, "top_cut": 4,
                                                                                         "best_of_top": 1}}, matches=[]))
        run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[], tournament={
            "players": 18, "date": "2026-12-07", "structure": {"rounds": 5, "best_of": 3, "top_cut": 8, "best_of_top": 3}}))
        cases = {
            "tournament.players": ([0, "16", True], 17),
            "tournament.date": (["2026-13-01", "06/12/2026", 20261206], "2026-12-06"),
            "tournament.structure.rounds": ([0, -1, "6"], 6),
            "tournament.structure.top_cut": ([-1, "8", True], 8),
            "tournament.structure.best_of_top": ([2, "3", True], 3),
        }
        for field, (bads, good) in cases.items():
            d = self.dispute(field)
            for bad in bads:
                self.assertRefused(d["id"], "value", value=bad)
            resolve(self.store, d["id"], "value", by="ctk", value=good, note="site de l'organisateur")
        t = next(x for x in self.store.all("tournaments") if x["status"] == "active")
        self.assertEqual((t["players"], t["date"], t["structure"]["rounds"], t["structure"]["top_cut"],
                          t["structure"]["best_of_top"]), (17, "2026-12-06", 6, 8, 3))
        self.assertNotIn("structure.rounds", t)                         # champ imbriqué, jamais une clé plate
        self.assertEqual(check(self.store, self.index), [])


class IntegriteTests(Base):
    def test_resolution_qui_casserait_l_integrite_refusee(self):
        run_import(self.store, self.index, doc(tournament={"structure": {"rounds": 5, "best_of": 3, "top_cut": 4}}, matches=[]))
        run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament={"structure": {"rounds": 6, "best_of": 3, "top_cut": 4}},
                                               matches=[{"round": 6, "a": A, "b": B, "result": "win"}]))
        d = self.dispute("tournament.structure.rounds")
        # garder 5 rondes rendrait le match de la ronde 6 impossible
        self.assertRefused(d["id"], "keep", note=None, contains="ronde 6")
        self.assertRefused(d["id"], "value", value=5, contains="ronde 6")
        resolve(self.store, d["id"], "incoming", by="ctk")
        self.assertEqual(check(self.store, self.index), [])

    def test_nul_precise_par_decision_manuelle_trace(self):
        d = self.match_conflict({"result": "draw"}, {"result": "win"}, draws_distinguished=False)
        resolve(self.store, d["id"], "value", by="ctk", value={"outcome": "intentional_draw", "winner": "draw"},
                note="l'organisateur confirme un nul volontaire")
        m = next(x for x in self.store.all("matches") if x["status"] == "active")
        self.assertEqual(m["outcome"], "intentional_draw")
        self.assertEqual((m["manual_result"]["outcome"], m["manual_result"]["by"]), ("intentional_draw", "ctk"))
        self.assertEqual(check(self.store, self.index), [])
        st = population(self.store, dataset="test")["matches"][m["id"]]
        self.assertEqual(st["reasons"], ["intentional_draw"])
        m["manual_result"] = None                                         # trace effacée à la main
        self.assertTrue(any("sans source qui distingue" in e for e in check(self.store, self.index)))

    def test_commande_resolve_en_echec_n_ecrit_rien(self):
        rank, _ = self.entry_conflict()
        self.store.save()
        before = files_of(self.store.root)
        self.assertEqual(cli.main(["--db", self.store.root, "resolve", rank["id"], "value", "--by", "ctk",
                                   "--value", "3"]), 2)                    # sans note
        self.assertEqual(cli.main(["--db", self.store.root, "resolve", rank["id"], "value", "--by", "ctk",
                                   "--value", "0", "--note", "test"]), 2)  # valeur invalide
        self.assertEqual(files_of(self.store.root), before)
        self.assertEqual(cli.main(["--db", self.store.root, "resolve", rank["id"], "value", "--by", "ctk",
                                   "--value", "3", "--note", "classement officiel"]), 0)


if __name__ == "__main__":
    unittest.main()
