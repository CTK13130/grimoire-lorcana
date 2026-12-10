"""Tests de la revue corrective de l'étape 1 :
ambiguïtés de rapprochement, fusion manuelle complète, transactions, phase des matchs, sauvegarde."""
import json
import os
import unittest
from unittest import mock

from meta.engine import merge as MG
from meta.engine import review as R  # noqa: F401
from meta.engine import store as S
from meta.engine.cli import check
from meta.engine.dedup import AMBIGUITY_MARGIN, best_match
from meta.engine.importer import ImportError_, run_import
from meta.engine.review import ReviewError, decide, pending
from meta.engine.store import Store, dumps
from meta.engine.tests.helpers import TmpMixin, doc


def T(id_, **k):
    base = {"id": id_, "name": "Tournoi des Lanternes", "date": "2026-12-06", "format": "core", "players": 16,
            "organizer": "Boutique Test", "external_ids": {}, "status": "active"}
    base.update(k)
    return base


NEW = {"name": "Tournoi des Lanternes", "date": "2026-12-06", "format": "core", "players": 16,
       "organizer": "Boutique Test", "external_ids": {}}


def state(store):
    return {n: [dumps(r) for r in store.all(n)] for n in S.TABLES}


# ---------------------------------------------------------------- 1. ambiguïtés -------
class AmbiguiteTests(unittest.TestCase):
    def test_candidat_unique_certain(self):
        r = best_match(NEW, [T("t_a")])
        self.assertEqual((r["level"], r["target"]["id"]), ("certain", "t_a"))

    def test_deux_certains_ambigu(self):
        r = best_match(NEW, [T("t_a"), T("t_b")])
        self.assertEqual(r["level"], "ambiguous")
        self.assertIsNone(r["target"])
        self.assertEqual([c["id"] for c in r["candidates"]], ["t_a", "t_b"])

    def test_plusieurs_probables_ambigu(self):
        new = dict(NEW, name="Tournoi Lanternes 2026", date="2026-12-07")
        r = best_match(new, [T("t_a"), T("t_b", date="2026-12-08", name="Tournoi des Lanternes 2026")])
        self.assertEqual({c["level"] for c in r["candidates"]}, {"probable"})
        self.assertEqual(r["level"], "ambiguous")

    def test_probable_et_incertain_proches_ambigu(self):
        new = dict(NEW, name="Coupe des Lanternes Etoilees", date="2026-12-07")
        cands = [T("t_a", name="Coupe des Lanternes Etoilees"), T("t_b", name="Coupe des Lanternes Etoilees", date="2026-12-10")]
        r = best_match(new, cands)
        lv = {c["id"]: (c["level"], c["score"]) for c in r["candidates"]}
        self.assertEqual(lv["t_a"][0], "probable")
        self.assertEqual(lv["t_b"][0], "uncertain")
        self.assertLessEqual(abs(lv["t_a"][1] - lv["t_b"][1]), AMBIGUITY_MARGIN)
        self.assertEqual(r["level"], "ambiguous")

    def test_probable_net_reste_probable(self):
        new = dict(NEW, name="Tournoi Lanternes 2026", date="2026-12-07")
        r = best_match(new, [T("t_a"), T("t_b", name="Coupe de Noël", organizer="Boutique Test", date="2026-12-07")])
        self.assertEqual((r["level"], r["target"]["id"]), ("probable", "t_a"))

    def test_certain_par_identifiant_l_emporte(self):
        new = dict(NEW, external_ids={"topdeck": "X1"})
        r = best_match(new, [T("t_a", external_ids={"topdeck": "X1"}, name="Autre"), T("t_b", date="2026-12-07")])
        self.assertEqual((r["level"], r["target"]["id"]), ("certain", "t_a"))

    def test_certain_concurrence_par_probable_proche_ambigu(self):
        r = best_match(NEW, [T("t_a"), T("t_b", date="2026-12-07", players=17)])
        self.assertEqual(r["level"], "ambiguous")

    def test_tournois_fusionnes_ignores(self):
        r = best_match(NEW, [T("t_a", status="merged"), T("t_b")])
        self.assertEqual((r["level"], r["target"]["id"]), ("certain", "t_b"))


class AmbiguiteImportTests(TmpMixin, unittest.TestCase):
    def _two_targets(self):
        run_import(self.store, self.index, doc(matches=[], tournament={"name": "Coupe des Lanternes Etoilees"}), now="2026-12-09")
        run_import(self.store, self.index, doc(collected_at="2026-12-09", matches=[],
                   tournament={"date": "2026-12-08", "name": "Coupe des Lanternes Etoilees"}), now="2026-12-09")
        # le second est incertain (2 jours) -> séparé
        rid = pending(self.store)[0]["id"]
        decide(self.store, rid, "distinct", by="ctk")

    def test_import_ambigu_demande_validation(self):
        self._two_targets()
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                         tournament={"date": "2026-12-07", "name": "Coupe des Lanternes Etoilees"}))
        self.assertEqual(rep["review"]["level"], "ambiguous")
        self.assertEqual(rep["tournament_status"], "pending_review")
        self.assertEqual(len(rep["review"]["candidates"]), 2)
        with self.assertRaises(ReviewError):
            decide(self.store, rep["review"]["id"], "merge", by="ctk")          # cible obligatoire
        with self.assertRaises(ReviewError):
            decide(self.store, rep["review"]["id"], "merge", by="ctk", target="t_inconnu")
        tgt = rep["review"]["candidates"][1]["id"]
        r = decide(self.store, rep["review"]["id"], "merge", by="ctk", target=tgt)
        self.assertEqual(r["target"], tgt)
        self.assertEqual(self.store.get("tournaments", rep["tournament_id"])["merged_into"], tgt)
        self.assertEqual(check(self.store, self.index), [])


# ------------------------------------------------------------ 2. fusion manuelle -------
class FusionManuelleTests(TmpMixin, unittest.TestCase):
    def _pending(self, entries=None, matches=None):
        run_import(self.store, self.index, doc(), now="2026-12-09")
        d2 = doc(collected_at="2026-12-10", tournament={"date": "2026-12-09"})
        if entries is not None:
            d2["entries"] = entries
        if matches is not None:
            d2["matches"] = matches
        rep = run_import(self.store, self.index, d2, now="2026-12-10")
        return rep

    def _active(self, name, tid):
        return [r for r in self.store.all(name) if r["tournament_id"] == tid and r["status"] == "active"]

    def test_matchs_identiques_reunis_sources_conservees(self):
        rep = self._pending()
        dst = rep["review"]["candidates"][0]["id"]
        decide(self.store, rep["review"]["id"], "merge", by="ctk", now="2026-12-11")
        ms = self._active("matches", dst)
        self.assertEqual(len(ms), 4)                               # 4 matchs, pas 8
        for m in ms:
            self.assertEqual(len(m["sources"]), 2)                 # les deux imports conservés
        absorbed = [m for m in self.store.all("matches") if m["status"] == "merged"]
        self.assertEqual(len(absorbed), 4)
        self.assertTrue(all(self.store.get("matches", m["merged_into"]) for m in absorbed))
        self.assertEqual(check(self.store, self.index), [])

    def test_resultat_contradictoire_journalise(self):
        rep = self._pending(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "loss"}])
        dst = rep["review"]["candidates"][0]["id"]
        r = decide(self.store, rep["review"]["id"], "merge", by="ctk")
        mc = [c for c in r["conflicts"] if c["field"] == "match.result"]
        self.assertEqual(len(mc), 1)
        g = self.store.get("merges", r["merge_id"])
        self.assertIn(mc[0], g["conflicts"])
        alice = next(e for e in self._active("entries", dst) if e["rank"] == 1)
        m = next(m for m in self._active("matches", dst) if m["round"] == 1)
        self.assertEqual(m["entry_a" if m["winner"] == "a" else "entry_b"], alice["id"])  # résultat existant gardé

    def test_resultat_inconnu_complete_par_la_fusion(self):
        run_import(self.store, self.index, doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "unknown"}]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament={"date": "2026-12-09"},
                         matches=[{"round": 1, "a": "Bob", "b": "Alice Martin", "result": "loss", "games": [0, 2]}]))
        r = decide(self.store, rep["review"]["id"], "merge", by="ctk")
        self.assertEqual([c["field"] for c in r["conflicts"]], ["tournament.date"])   # P5 : dates différentes
        m = self._active("matches", rep["review"]["candidates"][0]["id"])[0]
        self.assertEqual(m["outcome"], "played")
        self.assertEqual(sorted(m["games"].values()), [0, 0, 2])

    def test_conflits_de_participation_journalises(self):
        entries = [{"player": "Alice Martin", "rank": 2, "record": "3-1"}, {"player": "Dan", "rank": 5}]
        rep = self._pending(entries=entries, matches=[])
        dst = rep["review"]["candidates"][0]["id"]
        r = decide(self.store, rep["review"]["id"], "merge", by="ctk")
        fields = sorted(c["field"] for c in r["conflicts"])
        self.assertEqual(fields, ["entry.rank", "entry.record", "tournament.date"])   # P5 : dates différentes
        es = self._active("entries", dst)
        self.assertEqual(len(es), 4)
        alice = next(e for e in es if e["rank"] == 1)
        self.assertEqual(alice["record"], {"w": 4, "l": 0, "d": 0})   # valeur existante gardée
        self.assertEqual(alice["history"][-1]["event"], "absorbed_entry")
        dan = next(e for e in es if e["rank"] == 5)
        self.assertEqual(dan["history"][-1]["event"], "merged_tournament")

    def test_participations_et_matchs_remappes(self):
        rep = self._pending(entries=[{"player": "Dan", "rank": 4}, {"player": "Alice Martin"}],
                            matches=[{"round": 5, "a": "Dan", "b": "Alice Martin", "result": "win"}])
        dst = rep["review"]["candidates"][0]["id"]
        decide(self.store, rep["review"]["id"], "merge", by="ctk")
        ids = {e["id"] for e in self._active("entries", dst)}
        m = next(m for m in self._active("matches", dst) if m["round"] == 5)
        self.assertIn(m["entry_a"], ids)
        self.assertIn(m["entry_b"], ids)
        self.assertLess(m["entry_a"], m["entry_b"])
        dan = next(e for e in self._active("entries", dst) if e["rank"] == 4)
        self.assertEqual(m["entry_a" if m["winner"] == "a" else "entry_b"], dan["id"])
        self.assertEqual(check(self.store, self.index), [])

    def test_cartes_non_reconnues_remappees(self):
        rep = self._pending(entries=[{"player": "Chloé", "deck": "1 Inconnue"}], matches=[])
        dst = rep["review"]["candidates"][0]["id"]
        decide(self.store, rep["review"]["id"], "merge", by="ctk")
        ids = {e["id"] for e in self._active("entries", dst)}
        for u in self.store.all("unresolved"):
            self.assertEqual(u["tournament_id"], dst)
            self.assertIn(u["entry_id"], ids)

    def test_historique_conserve(self):
        rep = self._pending()
        decide(self.store, rep["review"]["id"], "merge", by="ctk")
        src = self.store.get("tournaments", rep["tournament_id"])
        self.assertEqual(src["status"], "merged")
        self.assertEqual(len(self.store.all("entries")), 6)   # 3 actives + 3 absorbées conservées
        self.assertEqual(len(self.store.all("matches")), 8)


# ------------------------------------------------------------------ 3. transactions -----
class TransactionTests(TmpMixin, unittest.TestCase):
    def test_erreur_apres_plusieurs_operations_import(self):
        run_import(self.store, self.index, doc(), now="2026-12-09")
        self.store.save()
        before_mem, before_disk = state(self.store), self.db_text()
        real = self.index.parse_deck
        calls = {"n": 0}

        def boom(text):
            calls["n"] += 1
            if calls["n"] == 3:   # tournoi, 2 participations et 2 decklists déjà préparés
                raise RuntimeError("panne simulée")
            return real(text)

        d = doc(collected_at="2026-12-11", tournament={"date": "2026-12-20", "name": "Autre tournoi"})
        with mock.patch.object(self.index, "parse_deck", side_effect=boom):
            with self.assertRaises(RuntimeError):
                run_import(self.store, self.index, d)
        self.assertEqual(calls["n"], 3)
        self.assertEqual(state(self.store), before_mem)
        self.assertEqual(self.db_text(), before_disk)

    def test_erreur_dans_les_matchs_annule_tout(self):
        before = state(self.store)
        d = doc()
        d["matches"].append({"round": 9, "a": "Bob", "b": "Chloé", "result": "win", "phase": "demi-finale"})
        with self.assertRaises(ImportError_):
            run_import(self.store, self.index, d)
        self.assertEqual(state(self.store), before)

    def test_erreur_pendant_une_fusion_annule_tout(self):
        run_import(self.store, self.index, doc())
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament={"date": "2026-12-09"}))
        before = state(self.store)
        with mock.patch.object(MG, "merge_match_into", side_effect=RuntimeError("panne simulée")):
            with self.assertRaises(RuntimeError):
                decide(self.store, rep["review"]["id"], "merge", by="ctk")
        self.assertEqual(state(self.store), before)
        self.assertEqual(self.store.get("reviews", rep["review"]["id"])["status"], "pending")

    def test_reprise_apres_interruption_pendant_save(self):
        self.store.save()
        run_import(self.store, self.index, doc(), now="2026-12-09")
        expected = state(self.store)
        real = os.replace
        calls = {"n": 0}

        def crash(a, b):
            real(a, b)
            calls["n"] += 1
            if calls["n"] == 2:          # journal écrit + 1 fichier remplacé, puis plantage
                raise KeyboardInterrupt("coupure simulée")

        with mock.patch.object(S.os, "replace", side_effect=crash):
            with self.assertRaises(KeyboardInterrupt):
                self.store.save()
        self.assertTrue(os.path.exists(os.path.join(self.store.root, S.JOURNAL)))
        recovered = Store(self.store.root)
        self.assertEqual(state(recovered), expected)
        self.assertFalse(os.path.exists(os.path.join(self.store.root, S.JOURNAL)))
        self.assertFalse([f for f in os.listdir(self.store.root) if f.endswith(".tmp")])

    def test_interruption_avant_validation_garde_l_ancien_etat(self):
        self.store.save()
        old = state(Store(self.store.root))
        run_import(self.store, self.index, doc(), now="2026-12-09")
        real = os.replace

        def crash(a, b):
            if os.path.basename(b) == S.JOURNAL:
                raise KeyboardInterrupt("coupure simulée")
            real(a, b)

        with mock.patch.object(S.os, "replace", side_effect=crash):
            with self.assertRaises(KeyboardInterrupt):
                self.store.save()
        recovered = Store(self.store.root)
        self.assertEqual(state(recovered), old)
        self.assertFalse([f for f in os.listdir(self.store.root) if f.endswith(".tmp")])


# ------------------------------------------------------------- 4. phase des matchs -----
class PhaseTests(TmpMixin, unittest.TestCase):
    def test_swiss_et_top_cut_distincts(self):
        d = doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "phase": "swiss"},
                         {"round": 1, "a": "Alice Martin", "b": "Bob", "result": "loss", "phase": "top"}])
        rep = run_import(self.store, self.index, d)
        self.assertEqual((rep["counts"]["matches_new"], rep["counts"]["matches_duplicate"]), (2, 0))
        self.assertEqual(sorted(m["phase"] for m in self.store.all("matches")), ["swiss", "top"])
        self.assertEqual(rep["conflicts"], [])

    def test_doublon_dans_la_meme_phase(self):
        run_import(self.store, self.index, doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "phase": "top"}]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", entries=[],
                         matches=[{"round": 1, "a": "Bob", "b": "Alice Martin", "result": "loss", "phase": "top"},
                                  {"round": 1, "a": "Bob", "b": "Alice Martin", "result": "loss", "phase": "swiss"}]))
        self.assertEqual((rep["counts"]["matches_duplicate"], rep["counts"]["matches_new"]), (1, 1))

    def test_phase_par_defaut_et_invalide(self):
        run_import(self.store, self.index, doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win"}]))
        self.assertEqual(self.store.all("matches")[0]["phase"], "swiss")
        with self.assertRaises(ImportError_):
            run_import(self.store, self.index, doc(collected_at="2026-12-12",
                       matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "phase": "finale"}]))

    def test_fusion_ne_melange_pas_les_phases(self):
        run_import(self.store, self.index, doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "phase": "swiss"}]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament={"date": "2026-12-09"},
                         matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "loss", "phase": "top"}]))
        r = decide(self.store, rep["review"]["id"], "merge", by="ctk")
        self.assertEqual([c["field"] for c in r["conflicts"]], ["tournament.date"])   # P5 : dates différentes
        act = [m for m in self.store.all("matches") if m["status"] == "active"]
        self.assertEqual(sorted(m["phase"] for m in act), ["swiss", "top"])

    def test_joueur_contre_lui_meme_refuse(self):
        with self.assertRaises(ImportError_):
            run_import(self.store, self.index, doc(matches=[{"round": 1, "a": "Bob", "b": "Bob", "result": "win"}]))


# ------------------------------------------------------------------ intégrité -----
class IntegriteTests(TmpMixin, unittest.TestCase):
    def test_check_detecte_doublon_actif(self):
        run_import(self.store, self.index, doc())
        m = self.store.all("matches")[0]
        self.store.put("matches", dict(m, id="m_copie"))
        self.assertTrue(any("doublon actif" in e for e in check(self.store, self.index)))

    def test_check_detecte_actif_sur_tournoi_fusionne(self):
        run_import(self.store, self.index, doc())
        self.store.all("tournaments")[0]["status"] = "merged"
        self.store.all("tournaments")[0]["merged_into"] = "t_inconnu"
        errs = check(self.store, self.index)
        self.assertTrue(any("fusionné dans un tournoi inconnu" in e for e in errs))
        self.assertTrue(any("actif mais rattaché" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
