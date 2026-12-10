"""Corrections procédurales :
  1. l'annulation d'une fusion restaure le statut exact d'avant (en attente compris) et rouvre la
     demande de validation, historiques conservés ;
  2. décision « rejeter » : import erroné rejeté avec motif obligatoire, données conservées,
     jamais compté, jamais réactivé (fusion, import, résolution).
Tous les tests travaillent dans des dossiers temporaires « test » ; les défauts sont injectés dans
ces dossiers, jamais dans meta/db."""
import copy
import hashlib
import json
import os
import unittest

from meta.engine import cli
from meta.engine.disputes import DisputeError, resolve
from meta.engine.importer import run_import
from meta.engine.integrity import check
from meta.engine.merge import MergeError, UnmergeRefused, merge_entries, merge_tournaments, unmerge
from meta.engine.population import population, summary
from meta.engine.review import ReviewError, decide, pending, reject_tournament
from meta.engine.store import dumps
from meta.engine.tests.helpers import TmpMixin, doc

NO_POLICY = {"exclude_possible_duplicates": False, "exclude_contested": False}


def state(store, without_history=False):
    """Copie de toutes les tables (avec ou sans historiques)."""
    out = {}
    for name, recs in store.t.items():
        rows = []
        for r in recs.values():
            r = copy.deepcopy(r)
            if without_history:
                r.pop("history", None)
            rows.append(dumps(r))
        out[name] = sorted(rows)
    return out


def of(store, table, tid):
    return [r for r in store.all(table) if r.get("tournament_id") == tid]


def disk(path):
    h = hashlib.sha256()
    for f in sorted(os.listdir(path)):
        with open(os.path.join(path, f), "rb") as fh:
            h.update(f.encode() + b"\0" + fh.read())
    return h.hexdigest()


class Base(TmpMixin, unittest.TestCase):
    def first(self, **over):
        rep = run_import(self.store, self.index, doc(**over), now="2026-12-09")
        self.assertEqual(rep["tournament_status"], "active")
        return rep

    def uncertain(self, **over):
        """Même événement, 3 jours plus tard : demande de validation (incertain)."""
        d = {"collected_at": "2026-12-10", "tournament": {"date": "2026-12-09"}}
        d.update(over)
        rep = run_import(self.store, self.index, doc(**d), now="2026-12-10")
        self.assertEqual(rep["tournament_status"], "pending_review")
        return rep

    def assertUnchanged(self, before):
        self.assertEqual(state(self.store), before)

    def assertClean(self):
        self.assertEqual(check(self.store, self.index), [])


# ============================================================ correction 1 ==============
class AnnulationFusionTests(Base):
    def test_fusion_manuelle_annulee_rouvre_la_demande(self):
        a = self.first()
        b = self.uncertain(entries=[{"player": "Dan", "rank": 4}], matches=[])
        bid, rid = b["tournament_id"], b["review"]["id"]
        before = state(self.store, without_history=True)
        r = decide(self.store, rid, "merge", by="ctk", note="même événement", now="2026-12-11")
        mid, conflicts = r["merge_id"], copy.deepcopy(r["conflicts"])
        self.assertEqual(self.store.get("tournaments", bid)["status"], "merged")
        unmerge(self.store, mid, by="ctk", reason="deux événements", now="2026-12-12", integrity=check)
        t = self.store.get("tournaments", bid)
        self.assertEqual(t["status"], "pending_review")                 # statut d'avant, pas « actif »
        self.assertIsNone(t["merged_into"])
        rv = self.store.get("reviews", rid)
        self.assertEqual(rv["status"], "pending")                        # demande rouverte
        self.assertEqual((rv["decision"], rv["target"], rv["merge_id"]), (None, None, None))
        self.assertEqual([h["event"] for h in rv["history"]], ["decided", "unmerge", "reopened"])
        prev = rv["history"][-1]["previous"]
        self.assertEqual((prev["decision"], prev["target"], prev["decided_by"], prev["note"], prev["merge_id"]),
                         ("merge", a["tournament_id"], "ctk", "même événement", mid))
        self.assertEqual(prev["conflicts"], conflicts)                    # décision précédente complète
        self.assertEqual([h["event"] for h in t["history"]], ["merged_tournament", "unmerge"])
        self.assertEqual(self.store.get("merges", mid)["status"], "undone")
        # données identiques à l'état d'avant la fusion (hors historiques)
        after = state(self.store, without_history=True)
        for name in ("tournaments", "entries", "matches", "unresolved", "decklists", "identity_links"):
            self.assertEqual(after[name], before[name], name)
        # la contestation ouverte par la fusion (dates différentes) est conservée, annulée
        created = self.store.get("merges", mid)["created_disputes"]
        self.assertTrue(created)
        self.assertTrue(all(self.store.get("disputes", d)["status"] == "cancelled" for d in created))
        pop = population(self.store, dataset="test")
        for e in of(self.store, "entries", bid):
            self.assertIn("tournament_not_active", pop["entries"][e["id"]]["reasons"])
        self.assertEqual([x["id"] for x in pending(self.store, "tournament")], [rid])
        self.assertClean()

    def test_nouvelles_decisions_apres_reouverture(self):
        for decision in ("distinct", "merge", "reject"):
            with self.subTest(decision=decision):
                self.tearDown()
                self.setUp()
                a = self.first()
                b = self.uncertain(entries=[{"player": "Dan", "rank": 4}], matches=[])
                first_mid = decide(self.store, b["review"]["id"], "merge", by="ctk", now="2026-12-11")["merge_id"]
                unmerge(self.store, first_mid, by="ctk", reason="erreur", now="2026-12-12", integrity=check)
                r2 = decide(self.store, b["review"]["id"], decision, by="ctk", now="2026-12-13",
                            note="import erroné" if decision == "reject" else None)
                expected = {"distinct": "active", "merge": "merged", "reject": "rejected"}[decision]
                self.assertEqual(self.store.get("tournaments", b["tournament_id"])["status"], expected)
                self.assertEqual([h["event"] for h in r2["history"]], ["decided", "unmerge", "reopened", "decided"])
                if decision == "merge":
                    self.assertNotEqual(r2["merge_id"], first_mid)
                    self.assertEqual(self.store.get("merges", first_mid)["status"], "undone")
                    self.assertEqual(self.store.get("tournaments", b["tournament_id"])["merged_into"], a["tournament_id"])
                self.assertClean()

    def test_fusion_automatique_annulee_redevient_active(self):
        self.first()
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10"), now="2026-12-10")
        self.assertTrue(rep["merge_id"])
        src = rep["imported_as"]
        unmerge(self.store, rep["merge_id"], by="ctk", reason="erreur", now="2026-12-11", integrity=check)
        self.assertEqual(self.store.get("tournaments", src)["status"], "active")   # son statut d'avant
        self.assertEqual(self.store.all("reviews"), [])                             # aucune demande créée
        self.assertClean()

    def test_annulation_refusee_si_la_demande_a_ete_alteree(self):
        self.first()
        b = self.uncertain(entries=[{"player": "Dan", "rank": 4}], matches=[])
        rid = b["review"]["id"]
        mid = decide(self.store, rid, "merge", by="ctk", now="2026-12-11")["merge_id"]
        cases = {
            "disparue": lambda s: s.t["reviews"].pop(rid),
            "autre fusion": lambda s: s.get("reviews", rid).update(merge_id="g_autre"),
            "plus décidée": lambda s: s.get("reviews", rid).update(status="cancelled"),
            "autre tournoi": lambda s: s.get("reviews", rid).update(tournament_id="t_autre"),
        }
        for name, alter in cases.items():
            with self.subTest(name):
                snap = self.store.snapshot()
                alter(self.store)
                before = state(self.store)
                with self.assertRaises(UnmergeRefused) as cm:
                    unmerge(self.store, mid, by="ctk", reason="x", now="2026-12-12")
                self.assertTrue(any(rid in p for p in cm.exception.problems), cm.exception.problems)
                self.assertUnchanged(before)
                self.store.restore(snap)
        unmerge(self.store, mid, by="ctk", reason="x", now="2026-12-12", integrity=check)   # intacte : acceptée
        self.assertClean()

    def test_annulations_en_chaine(self):
        a = self.first()
        b = self.uncertain(entries=[{"player": "Dan", "rank": 4}], matches=[])
        g1 = decide(self.store, b["review"]["id"], "merge", by="ctk", now="2026-12-11")["merge_id"]
        c = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                       tournament={"name": "Grand Prix Lumineux", "organizer": "Autre Boutique"},
                       entries=[{"player": "Eve", "rank": 1}]), now="2026-12-10")
        self.assertEqual(c["tournament_status"], "active")
        g2 = merge_tournaments(self.store, a["tournament_id"], c["tournament_id"], level="manual", score=None,
                               reasons=["test"], by="ctk", now="2026-12-12")["id"]
        with self.assertRaises(UnmergeRefused):
            unmerge(self.store, g1, by="ctk", reason="x", now="2026-12-13")    # ordre inverse exigé
        unmerge(self.store, g2, by="ctk", reason="x", now="2026-12-13", integrity=check)
        self.assertEqual(self.store.get("tournaments", a["tournament_id"])["status"], "active")
        unmerge(self.store, g1, by="ctk", reason="x", now="2026-12-14", integrity=check)
        self.assertEqual(self.store.get("tournaments", b["tournament_id"])["status"], "pending_review")
        self.assertEqual(self.store.get("reviews", b["review"]["id"])["status"], "pending")
        self.assertClean()

    def test_fusion_directe_d_un_tournoi_en_attente_refusee(self):
        a = self.first()
        b = self.uncertain()
        before = state(self.store)
        with self.assertRaises(MergeError) as cm:
            merge_tournaments(self.store, b["tournament_id"], a["tournament_id"], level="manual", score=None,
                              reasons=[], by="ctk", now="2026-12-11")
        self.assertIn("attend une décision", str(cm.exception))
        self.assertUnchanged(before)

    def test_integrite_statuts_et_demandes(self):
        a = self.first()
        b = self.uncertain()
        rid, bid = b["review"]["id"], b["tournament_id"]
        self.assertClean()
        defects = {
            "en attente sans demande": (lambda s: s.get("reviews", rid).update(status="decided", decision="distinct"),
                                        "en attente de validation avec 0"),
            "demande en attente, tournoi actif": (lambda s: s.get("tournaments", bid).update(status="active"),
                                                  "alors que le tournoi est active"),
            "merge sans fusion": (lambda s: (s.get("reviews", rid).update(status="decided", decision="merge"),
                                             s.get("tournaments", bid).update(status="active")),
                                  "sans fusion appliquée"),
            "statut inconnu": (lambda s: s.get("tournaments", a["tournament_id"]).update(status="archived"),
                               "statut de tournoi inconnu"),
            "deux demandes": (lambda s: s.put("reviews", dict(copy.deepcopy(s.get("reviews", rid)), id="v_double")),
                              "2 demande(s)"),
        }
        for name, (inject, msg) in defects.items():
            with self.subTest(name):
                snap = self.store.snapshot()
                inject(self.store)
                errs = check(self.store, self.index)
                self.assertTrue(any(msg in e for e in errs), errs)
                self.store.restore(snap)
        self.assertClean()


# ============================================================ correction 2 ==============
class RejetTests(Base):
    def bo_error(self):
        """Tournoi correct (BO3) puis import erroné du même événement en BO1 : en attente."""
        good = self.first()
        bad = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                         tournament={"structure": {"rounds": 6, "best_of": 1, "top_cut": 4}}), now="2026-12-10")
        self.assertEqual(bad["tournament_status"], "pending_review")
        return good, bad

    def test_motif_obligatoire(self):
        good, bad = self.bo_error()
        before = state(self.store)
        for note in (None, "", "   "):
            with self.assertRaises(ReviewError) as cm:
                decide(self.store, bad["review"]["id"], "reject", by="ctk", note=note)
            self.assertIn("motif", str(cm.exception))
            with self.assertRaises(ReviewError):
                reject_tournament(self.store, good["tournament_id"], by="ctk", reason=note)
        with self.assertRaises(ReviewError):
            decide(self.store, bad["review"]["id"], "reject", by="", note="motif")
        with self.assertRaises(ReviewError):
            decide(self.store, bad["review"]["id"], "reject", by="ctk", note="motif", target=good["tournament_id"])
        self.assertUnchanged(before)

    def test_rejet_depuis_une_demande(self):
        good, bad = self.bo_error()
        bid, rid = bad["tournament_id"], bad["review"]["id"]
        with self.assertRaises(MergeError):                                 # BO1 / BO3 : fusion refusée
            decide(self.store, rid, "merge", by="ctk")
        before = state(self.store, without_history=True)
        decide(self.store, rid, "reject", by="ctk", note="  BO1 erroné, fichier corrigé importé  ", now="2026-12-11")
        t = self.store.get("tournaments", bid)
        self.assertEqual(t["status"], "rejected")
        self.assertEqual({k: t["rejection"][k] for k in ("by", "at", "reason", "review", "import_runs")},
                         {"by": "ctk", "at": "2026-12-11", "reason": "BO1 erroné, fichier corrigé importé",
                          "review": rid, "import_runs": [bad["run_id"]]})
        self.assertEqual(t["history"][-1]["event"], "rejected")
        rv = self.store.get("reviews", rid)
        self.assertEqual((rv["status"], rv["decision"], rv["decided_by"], rv["note"]),
                         ("decided", "reject", "ctk", "BO1 erroné, fichier corrigé importé"))
        self.assertEqual(rv["history"][-1]["reason"], "BO1 erroné, fichier corrigé importé")
        # données conservées : seuls le statut et le bloc de rejet changent sur le tournoi
        after = state(self.store, without_history=True)
        for name in ("entries", "matches", "unresolved", "decklists", "import_runs", "merges", "disputes"):
            self.assertEqual(after[name], before[name], name)
        self.assertTrue(of(self.store, "entries", bid))
        self.assertEqual(pending(self.store), [])
        self.assertClean()

    def test_jamais_compte_quelle_que_soit_la_politique(self):
        good, bad = self.bo_error()
        decide(self.store, bad["review"]["id"], "reject", by="ctk", note="import erroné")
        bid = bad["tournament_id"]
        for policy in (None, NO_POLICY):
            pop = population(self.store, policy, dataset="test")
            for e in of(self.store, "entries", bid):
                self.assertFalse(pop["entries"][e["id"]]["counted"])
                self.assertIn("tournament_rejected", pop["entries"][e["id"]]["reasons"])
                self.assertNotIn("tournament_not_active", pop["entries"][e["id"]]["reasons"])
            for m in of(self.store, "matches", bid):
                self.assertIn("tournament_rejected", pop["matches"][m["id"]]["reasons"])
            for e in of(self.store, "entries", good["tournament_id"]):
                self.assertNotIn("tournament_rejected", pop["entries"][e["id"]]["reasons"])
        s = summary(population(self.store, dataset="test"))
        self.assertEqual(s["entries_excluded_by_reason"].get("tournament_rejected"), len(of(self.store, "entries", bid)))

    def test_rejet_direct_d_un_tournoi_isole(self):
        rep = self.first(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "games": [2, 0]}])
        tid = rep["tournament_id"]
        t = reject_tournament(self.store, tid, by="ctk", reason="événement inexistant", now="2026-12-11")
        self.assertEqual(t["status"], "rejected")
        self.assertIsNone(t["rejection"]["review"])
        self.assertEqual(t["rejection"]["import_runs"], [rep["run_id"]])
        pop = population(self.store, dataset="test")
        self.assertEqual(summary(pop)["entries_counted"], 0)
        self.assertEqual(summary(pop)["matches_counted"], 0)
        self.assertClean()

    def test_rejet_refuse_si_les_conditions_ne_sont_pas_reunies(self):
        a = self.first()
        b = self.uncertain(entries=[{"player": "Dan", "rank": 4}], matches=[])
        aid, bid = a["tournament_id"], b["tournament_id"]
        before = state(self.store)
        cases = [(bid, "en attente de validation"),                      # passer par sa demande
                 (aid, "candidat de la demande en attente")]
        for tid, msg in cases:
            with self.assertRaises(ReviewError) as cm:
                reject_tournament(self.store, tid, by="ctk", reason="x")
            self.assertIn(msg, str(cm.exception))
            self.assertUnchanged(before)
        mid = decide(self.store, b["review"]["id"], "merge", by="ctk", now="2026-12-11")["merge_id"]
        before = state(self.store)
        for tid, msg in ((aid, "a absorbé"), (bid, "fusionné dans")):
            with self.assertRaises(ReviewError) as cm:
                reject_tournament(self.store, tid, by="ctk", reason="x")
            self.assertIn(msg, str(cm.exception))
            self.assertUnchanged(before)
        unmerge(self.store, mid, by="ctk", reason="x", now="2026-12-12", integrity=check)
        decide(self.store, b["review"]["id"], "reject", by="ctk", note="doublon erroné")
        before = state(self.store)
        with self.assertRaises(ReviewError) as cm:
            reject_tournament(self.store, bid, by="ctk", reason="x")
        self.assertIn("déjà rejeté", str(cm.exception))
        self.assertUnchanged(before)
        self.assertClean()

    def test_rejet_refuse_apres_une_fusion_de_participations(self):
        rep = run_import(self.store, self.index, doc(matches=[]), anonymous=True, now="2026-12-09")
        es = of(self.store, "entries", rep["tournament_id"])
        merge_entries(self.store, es[0]["id"], es[1]["id"], by="ctk", now="2026-12-10")
        before = state(self.store)
        with self.assertRaises(ReviewError) as cm:
            reject_tournament(self.store, rep["tournament_id"], by="ctk", reason="x")
        self.assertTrue(str(cm.exception).startswith("rejet refusé"), cm.exception)   # refus explicite
        self.assertIn("fusion de participations", str(cm.exception))
        self.assertIn("l'annuler d'abord", str(cm.exception))
        self.assertUnchanged(before)

    def test_contestations_et_demandes_annulees_historique_conserve(self):
        entries = [{"player": "Alice Martin", "rank": 1}, {"player": "Bob", "rank": 2},
                   {"player": "Alice Martin", "rank": 3}]          # même joueur, rangs différents : contestation
        rep = self.first(entries=entries, matches=[])
        tid = rep["tournament_id"]
        disputes = [d for d in self.store.all("disputes") if d["status"] == "open"]
        self.assertEqual(len(disputes), 1)
        did = disputes[0]["id"]
        es = of(self.store, "entries", tid)
        # demande de doublon en attente injectée dans le dossier de test (cas défensif)
        self.store.put("reviews", {"id": "v_inj", "kind": "entry", "tournament_id": tid, "entry_id": es[0]["id"],
                                   "level": "possible_duplicate", "merge_id": None,
                                   "candidates": [{"id": es[1]["id"], "reasons": ["test"]}], "status": "pending",
                                   "created_at": "2026-12-09", "decided_at": None, "decision": None, "target": None,
                                   "decided_by": None, "note": None, "history": []})
        self.assertClean()
        t = reject_tournament(self.store, tid, by="ctk", reason="fichier d'un autre événement", now="2026-12-11")
        d = self.store.get("disputes", did)
        self.assertEqual(d["status"], "cancelled")
        self.assertIsNone(d["resolution"])
        self.assertEqual([h["event"] for h in d["history"]], ["opened", "cancelled"])     # rien d'écrasé
        self.assertEqual(d["history"][-1]["by"], "ctk")
        self.assertIn("fichier d'un autre événement", d["history"][-1]["reason"])
        self.assertTrue(d["kept"] is not None and d["incoming"] is not None)
        marked = self.store.get(d["records"][0]["table"], d["records"][0]["id"])
        self.assertEqual(marked["disputes"], [])
        self.assertEqual(marked["history"][-1]["event"], "dispute_cancelled")
        rv = self.store.get("reviews", "v_inj")
        self.assertEqual(rv["status"], "cancelled")
        self.assertIn("rejeté", rv["history"][-1]["reason"])
        self.assertEqual((t["rejection"]["cancelled_disputes"], t["rejection"]["cancelled_reviews"]), ([did], ["v_inj"]))
        with self.assertRaises(DisputeError):
            resolve(self.store, did, "keep", by="ctk")
        self.assertClean()

    def test_resolution_refusee_sur_un_tournoi_rejete(self):
        rep = self.first(matches=[])
        tid = rep["tournament_id"]
        reject_tournament(self.store, tid, by="ctk", reason="import erroné")
        e = of(self.store, "entries", tid)[0]
        # défaut injecté : contestation ouverte sur une participation du tournoi rejeté
        self.store.put("disputes", {"id": "x_inj", "field": "entry.rank", "records": [{"table": "entries", "id": e["id"]}],
                                    "kept": 1, "incoming": 2, "detail": {}, "origin": {"import_run": "r_x"},
                                    "status": "open", "created_at": "2026-12-11", "resolution": None, "history": []})
        e.setdefault("disputes", []).append("x_inj")
        self.assertTrue(any("contestation ouverte sur le tournoi rejeté" in x for x in check(self.store, self.index)))
        before = state(self.store)
        for decision, value, note in (("keep", None, None), ("incoming", None, None), ("value", 5, "vu")):
            with self.assertRaises(DisputeError) as cm:
                resolve(self.store, "x_inj", decision, by="ctk", value=value, note=note)
            self.assertIn("rejeté", str(cm.exception))
        self.assertUnchanged(before)

    def test_jamais_reactive(self):
        good, bad = self.bo_error()
        bid = bad["tournament_id"]
        decide(self.store, bad["review"]["id"], "reject", by="ctk", note="BO erroné")
        self.assertClean()
        before = state(self.store)
        # fusion : ni source ni cible
        for src, dst in ((bid, good["tournament_id"]), (good["tournament_id"], bid)):
            with self.assertRaises(MergeError) as cm:
                merge_tournaments(self.store, src, dst, level="manual", score=None, reasons=[], by="ctk")
            self.assertIn("rejeté", str(cm.exception))
        es = of(self.store, "entries", bid)
        with self.assertRaises(MergeError) as cm:
            merge_entries(self.store, es[0]["id"], es[1]["id"], by="ctk")
        self.assertIn("est rejeté : aucune fusion possible", str(cm.exception))
        # décision : la demande est close
        with self.assertRaises(ReviewError):
            decide(self.store, bad["review"]["id"], "distinct", by="ctk")
        # réimport du même fichier : reconnu, rien ne change
        same = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                          tournament={"structure": {"rounds": 6, "best_of": 1, "top_cut": 4}}), now="2026-12-15")
        self.assertEqual(same["status"], "already_imported")
        self.assertUnchanged(before)
        # import qui lui ressemble (même BO1, autre collecte) : signalé, jamais rapproché ni réactivé
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-11", matches=[],
                         tournament={"structure": {"rounds": 6, "best_of": 1, "top_cut": 4}}), now="2026-12-15")
        self.assertTrue(any(f"ressemble au tournoi rejeté {bid}" in w and "BO erroné" in w for w in rep["warnings"]))
        self.assertTrue(any(bid in w for w in self.store.get("import_runs", rep["run_id"])["warnings"]))
        self.assertNotEqual(rep["tournament_id"], bid)
        for r in self.store.all("reviews"):
            self.assertNotIn(bid, [c["id"] for c in r.get("candidates", []) if r["status"] == "pending"])
        self.assertEqual(self.store.get("tournaments", bid)["status"], "rejected")
        self.assertEqual(json.loads(dumps(self.store.get("tournaments", bid))),
                         json.loads([x for x in before["tournaments"] if f'"id":"{bid}"' in x.replace(" ", "")][0]))
        self.assertClean()

    def test_scenario_bo_fichier_corrige_puis_rejet(self):
        # l'import erroné arrive en premier, le fichier corrigé ensuite
        bad = self.first(matches=[], tournament={"structure": {"rounds": 6, "best_of": 1, "top_cut": 4}})
        good = run_import(self.store, self.index, doc(collected_at="2026-12-10"), now="2026-12-10")
        self.assertEqual(good["tournament_status"], "pending_review")
        with self.assertRaises(ReviewError):        # candidat d'une demande en attente : décider d'abord
            reject_tournament(self.store, bad["tournament_id"], by="ctk", reason="BO erroné")
        decide(self.store, good["review"]["id"], "distinct", by="ctk", note="fichier corrigé")
        reject_tournament(self.store, bad["tournament_id"], by="ctk", reason="BO erroné, remplacé")
        pop = population(self.store, dataset="test")
        counted = {self.store.get("entries", k)["tournament_id"] for k, v in pop["entries"].items() if v["counted"]}
        self.assertEqual(counted, {good["tournament_id"]})                 # un seul événement compté
        self.assertEqual(pending(self.store), [])
        self.assertClean()

    def test_annulation_d_une_fusion_automatique_puis_rejet(self):
        a = self.first()
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10"), now="2026-12-10")
        unmerge(self.store, rep["merge_id"], by="ctk", reason="fichier erroné", now="2026-12-11", integrity=check)
        reject_tournament(self.store, rep["imported_as"], by="ctk", reason="fichier erroné", now="2026-12-12")
        pop = population(self.store, dataset="test")
        counted = {self.store.get("entries", k)["tournament_id"] for k, v in pop["entries"].items() if v["counted"]}
        self.assertEqual(counted, {a["tournament_id"]})
        self.assertClean()

    def test_integrite_des_rejets(self):
        good, bad = self.bo_error()
        bid, rid = bad["tournament_id"], bad["review"]["id"]
        decide(self.store, rid, "reject", by="ctk", note="BO erroné")
        self.assertClean()
        e = of(self.store, "entries", bid)[0]
        defects = {
            "motif vide": (lambda s: s.get("tournaments", bid)["rejection"].update(reason=" "), "bloc de rejet complet"),
            "sans bloc": (lambda s: s.get("tournaments", bid).pop("rejection"), "bloc de rejet complet"),
            "réactivé à la main": (lambda s: s.get("tournaments", bid).update(status="active"),
                                   "bloc de rejet sur un tournoi non rejeté"),
            "demande incohérente": (lambda s: s.get("reviews", rid).update(decision="distinct"),
                                    "n'est pas décidée « reject »"),
            "doublon en attente": (lambda s: s.put("reviews", {"id": "v_x", "kind": "entry", "tournament_id": bid,
                                                               "entry_id": e["id"], "candidates": [], "status": "pending"}),
                                   "demande de doublon en attente dans le tournoi rejeté"),
            "candidat rejeté": (lambda s: s.get("reviews", rid).update(status="pending") or
                                s.put("reviews", {"id": "v_y", "kind": "tournament", "tournament_id": good["tournament_id"],
                                                  "candidates": [{"id": bid}], "status": "pending"}),
                                "candidat rejeté"),
            "fusion appliquée": (lambda s: s.put("merges", {"id": "g_x", "kind": "tournament", "status": "applied",
                                                            "target": bid, "merged": good["tournament_id"]}),
                                 "fusion appliquée touchant le tournoi rejeté"),
        }
        for name, (inject, msg) in defects.items():
            with self.subTest(name):
                snap = self.store.snapshot()
                inject(self.store)
                errs = check(self.store, self.index)
                self.assertTrue(any(msg in x for x in errs), errs)
                self.store.restore(snap)
        self.assertClean()


class RejetCliTests(Base):
    def run_cli(self, *args):
        return cli.main(["--db", self.store.root, *args])

    def test_decide_reject_et_reject(self):
        good = self.first()
        bad = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                         tournament={"structure": {"rounds": 6, "best_of": 1, "top_cut": 4}}), now="2026-12-10")
        self.store.save()
        root = self.store.root
        h = disk(root)
        self.assertEqual(self.run_cli("decide", bad["review"]["id"], "reject", "--by", "ctk"), 2)   # sans motif
        self.assertEqual(self.run_cli("reject", bad["tournament_id"], "--by", "ctk", "--reason", "x"), 2)  # en attente
        self.assertEqual(disk(root), h)                                                            # rien écrit
        self.assertEqual(self.run_cli("decide", bad["review"]["id"], "reject", "--by", "ctk", "--note", "BO erroné"), 0)
        self.assertEqual(self.run_cli("reject", good["tournament_id"], "--by", "ctk", "--reason", "test"), 0)
        from meta.engine.store import Store
        s = Store(root)
        self.assertEqual({s.get("tournaments", x)["status"] for x in (good["tournament_id"], bad["tournament_id"])},
                         {"rejected"})
        self.assertEqual(check(s, self.index), [])
        h = disk(root)
        self.assertEqual(self.run_cli("reject", good["tournament_id"], "--by", "ctk", "--reason", "encore"), 2)
        self.assertEqual(disk(root), h)


if __name__ == "__main__":
    unittest.main()
