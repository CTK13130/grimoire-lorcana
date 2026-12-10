"""Tests du lot de corrections 2 : C5 données contestées, C6 validation des decklists,
C7 traçabilité de la base de cartes, S5 doublons possibles exclus des analyses."""
import copy
import json
import os
import shutil
import tempfile
import unittest

from meta.engine import cli
from meta.engine.cards import CardIndex, divergences
from meta.engine.decks import UNLIMITED, copy_limit
from meta.engine.disputes import DisputeError, resolve
from meta.engine.importer import ImportError_, run_import
from meta.engine.integrity import check
from meta.engine.merge import UnmergeRefused, unmerge
from meta.engine.population import entry_status, population, summary
from meta.engine.review import decide, pending
from meta.engine.store import TABLES, Store, dumps
from meta.engine.tests.helpers import DECK_FR, FIX, KEY, TmpMixin, doc, new_store

DECK_LINES = [l for l in DECK_FR.splitlines() if l and l[0].isdigit() or l.endswith("x4")]


def deck(*extra, drop=0):
    """La liste de 60 cartes de référence (Ambre/Émeraude), moins `drop` lignes, plus des lignes."""
    lines = [l for l in DECK_FR.splitlines()]
    card_lines = [i for i, l in enumerate(lines) if l and not l.startswith("#") and not l.startswith("Personnages")]
    for i in card_lines[:drop]:
        lines[i] = ""
    return "\n".join([l for l in lines if l] + list(extra))


def one(store, rank=1):
    return next(e for e in store.all("entries") if e["rank"] == rank and e.get("status", "active") == "active")


def state(store):
    return {n: [dumps(r) for r in store.all(n)] for n in TABLES}


# ==================================================================== C6 =================
class C6ValidationTests(TmpMixin, unittest.TestCase):
    def v(self, deck_text, rank=1):
        run_import(self.store, self.index, doc(matches=[], entries=[{"player": "Dan", "rank": rank, "deck": deck_text}]))
        return one(self.store, rank)["deck_validation"]

    def codes(self, v):
        return [i["code"] for i in v["issues"]]

    def test_liste_de_59_cartes(self):
        v = self.v(deck("3 Lenny - Jumelles jouet", drop=1))            # 56 + 3 = 59
        self.assertEqual(v["total"], 59)
        self.assertEqual((v["received"], v["complete"], v["conform"]), (True, True, False))
        self.assertEqual(self.codes(v), ["under_60"])

    def test_liste_de_60_cartes(self):
        v = self.v(deck())
        self.assertEqual((v["total"], v["complete"], v["conform"], v["issues"]), (60, True, True, []))

    def test_liste_de_61_cartes(self):
        v = self.v(deck("1 Lenny - Jumelles jouet"))
        self.assertEqual((v["total"], v["conform"]), (61, True))

    def test_plus_de_4_exemplaires(self):
        v = self.v(deck("1 Ariel - Sur des jambes humaines"))
        self.assertFalse(v["conform"])
        issue = v["issues"][0]
        self.assertEqual(issue["code"], "too_many_copies")
        self.assertEqual(issue["cards"], {"ariel sur des jambes humaines": {"qty": 5, "max": 4}})

    def test_reimpressions_comptees_ensemble(self):
        v = self.v(deck("2 Stitch - Rock star (1-23)", "3 Stitch - Rock star (9-3)"))
        self.assertIn("too_many_copies", self.codes(v))

    def test_plus_de_2_encres(self):
        v = self.v(deck("1 Mme Indestructible - Super extensible"))
        self.assertEqual(self.codes(v), ["too_many_inks"])
        self.assertEqual(v["issues"][0]["inks"], ["Amber", "Amethyst", "Emerald"])

    def test_carte_bicolore_dans_ses_encres(self):
        v = self.v(deck("1 Peg - Née pour la scène"))
        self.assertTrue(v["conform"])

    def test_carte_inconnue(self):
        v = self.v(deck("1 Carte Qui N'Existe Pas"))
        self.assertEqual((v["received"], v["complete"], v["conform"]), (True, False, False))
        self.assertEqual(self.codes(v), ["unknown_cards"])

    def test_liste_conforme_et_liste_absente(self):
        run_import(self.store, self.index, doc(matches=[], entries=[{"player": "Dan", "rank": 1, "deck": deck()},
                                                                    {"player": "Eve", "rank": 2}]))
        self.assertTrue(one(self.store, 1)["deck_validation"]["conform"])
        v2 = one(self.store, 2)["deck_validation"]
        self.assertEqual((v2["received"], v2["complete"], v2["conform"]), (False, False, False))

    def test_listes_incorrectes_conservees(self):
        run_import(self.store, self.index, doc(matches=[], entries=[{"player": "Dan", "rank": 1, "deck": deck("1 Ariel - Sur des jambes humaines")}]))
        d = self.store.get("decklists", one(self.store)["decklist_id"])
        self.assertEqual(d["total"], 61)
        self.assertEqual(d["issues"][0]["code"], "too_many_copies")
        self.assertEqual(check(self.store, self.index), [])

    def test_exclusion_des_listes_non_conformes_des_analyses(self):
        run_import(self.store, self.index, doc(matches=[], entries=[
            {"player": "A", "rank": 1, "deck": deck()},
            {"player": "B", "rank": 2, "deck": deck("1 Ariel - Sur des jambes humaines")},
            {"player": "C", "rank": 3, "deck": deck(drop=1)},
            {"player": "D", "rank": 4, "deck": deck("1 Inconnue")},
            {"player": "E", "rank": 5}]))
        st = {e["rank"]: entry_status(self.store, e) for e in self.store.all("entries")}
        self.assertTrue(all(s["counted"] for s in st.values()))              # participations comptées
        self.assertEqual([r for r, s in sorted(st.items()) if s["deck_usable"]], [1])
        self.assertEqual(st[2]["deck_reasons"], ["deck_not_conform"])
        self.assertEqual(st[4]["deck_reasons"], ["deck_incomplete"])
        self.assertEqual(st[5]["deck_reasons"], ["no_deck"])
        s = summary(population(self.store, dataset="test"))
        self.assertEqual(s["decks_usable"], 1)


class C6LimitesEcritesTests(unittest.TestCase):
    def test_limites_lues_dans_le_texte(self):
        self.assertEqual(copy_limit({"fullText": "Vous pouvez avoir jusqu'à 99 copies de Chiot dalmatien - Frétille de joie dans votre deck."}), 99)
        self.assertEqual(copy_limit({"fullText": "Vous pouvez avoir n'importe quel nombre de copies de Microrobots dans votre deck."}), UNLIMITED)
        self.assertEqual(copy_limit({"fullText": "Vous ne pouvez avoir au maximum que 2 exemplaires de La Pantoufle de Verre dans votre deck."}), 2)
        self.assertEqual(copy_limit({"fullText": "You may have up to 99 copies of Dalmatian Puppy - Tail Wagger in your deck."}), 99)
        self.assertEqual(copy_limit({"fullText": "Choisissez n'importe quel nombre de personnages."}), 4)

    @unittest.skipUnless(os.environ.get("META_CARDS"), "META_CARDS non défini")
    def test_limites_dans_la_vraie_base(self):
        ix = CardIndex.load(os.environ["META_CARDS"])
        self.assertEqual(copy_limit(ix.by_id["3-4"]), 99)
        self.assertEqual(copy_limit(ix.by_id["6-167"]), UNLIMITED)
        self.assertEqual(copy_limit(ix.by_id["7-44"]), 2)
        others = [cid for cid, c in ix.by_id.items() if copy_limit(c) != 4]
        self.assertEqual(sorted(others), ["3-4", "6-167", "7-208", "7-44", "8-38"])


# ==================================================================== C5 =================
class C5ContestationTests(TmpMixin, unittest.TestCase):
    def conflict_setup(self):
        run_import(self.store, self.index, doc(), now="2026-12-09")
        self.before = {e["id"]: copy.deepcopy(e) for e in self.store.all("entries")}
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                         entries=[{"player": "Bob", "rank": 3, "record": "2-2"}]), now="2026-12-10")
        return rep

    def test_un_conflit_marque_les_donnees(self):
        rep = self.conflict_setup()
        c = next(c for c in rep["conflicts"] if c["field"] == "entry.rank")
        d = self.store.get("disputes", c["dispute_id"])
        self.assertEqual((d["status"], d["kept"], d["incoming"]), ("open", 2, 3))
        self.assertEqual(d["origin"], {"merge": rep["merge_id"]})
        bob = self.store.get("entries", c["entry"])
        self.assertIn(d["id"], bob["disputes"])
        self.assertEqual(bob["rank"], 2)                                    # valeur existante gardée
        self.assertEqual(check(self.store, self.index), [])

    def test_donnees_non_concernees_inchangees(self):
        rep = self.conflict_setup()
        bob_id = next(c["entry"] for c in rep["conflicts"] if c["field"] == "entry.rank")
        for eid, before in self.before.items():
            if eid == bob_id:
                continue
            self.assertEqual(self.store.get("entries", eid), before)
        for m in self.store.all("matches"):
            self.assertNotIn("disputes", m)

    def test_resolution_conserve_l_historique(self):
        rep = self.conflict_setup()
        did = next(c["dispute_id"] for c in rep["conflicts"] if c["field"] == "entry.rank")
        bob_id = next(c["entry"] for c in rep["conflicts"] if c["field"] == "entry.rank")
        d = resolve(self.store, did, "incoming", by="ctk", note="classement officiel", now="2026-12-11")
        bob = self.store.get("entries", bob_id)
        self.assertEqual(bob["rank"], 3)
        self.assertNotIn(did, bob["disputes"])
        self.assertEqual(bob["history"][-1]["event"], "dispute_resolved")
        self.assertEqual(d["resolution"]["previous"], 2)
        self.assertEqual([h["event"] for h in d["history"]], ["opened", "resolved"])
        self.assertEqual(self.store.get("disputes", did)["kept"], 2)         # les deux valeurs restent écrites
        with self.assertRaises(DisputeError):
            resolve(self.store, did, "keep", by="ctk")
        self.assertEqual(check(self.store, self.index), [])

    def test_resolution_keep_et_value(self):
        rep = self.conflict_setup()
        ds = {c["field"]: c["dispute_id"] for c in rep["conflicts"]}
        resolve(self.store, ds["entry.rank"], "keep", by="ctk")
        resolve(self.store, ds["entry.record"], "value", by="ctk", value={"w": 3, "l": 1, "d": 0},
                note="feuille de résultats de l'organisateur")   # note obligatoire pour une valeur saisie
        bob = self.store.get("entries", next(c["entry"] for c in rep["conflicts"] if c["field"] == "entry.rank"))
        self.assertEqual((bob["rank"], bob["record"], bob["disputes"]), (2, {"w": 3, "l": 1, "d": 0}, []))

    def test_resultat_de_match_conteste_puis_tranche(self):
        run_import(self.store, self.index, doc(matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win"}]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", entries=[],
                         matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "loss"}]))
        c = next(c for c in rep["conflicts"] if c["field"] == "match.result")
        m = self.store.get("matches", c["match"])
        self.assertTrue(m["disputes"])
        self.assertFalse(population(self.store, dataset="test")["matches"][m["id"]]["counted"])       # exclu par défaut
        flagged = population(self.store, dataset="test", policy={"exclude_contested": False})["matches"][m["id"]]
        self.assertEqual((flagged["counted"], flagged["flags"]), (True, ["contested"]))  # ou signalé
        w_before = m["winner"]
        resolve(self.store, c["dispute_id"], "incoming", by="ctk")
        self.assertNotEqual(self.store.get("matches", m["id"])["winner"], w_before)
        self.assertTrue(population(self.store, dataset="test")["matches"][m["id"]]["counted"])

    def test_participation_contestee_exclue_ou_signalee(self):
        rep = self.conflict_setup()
        bob_id = next(c["entry"] for c in rep["conflicts"] if c["field"] == "entry.rank")
        st = population(self.store, dataset="test")["entries"][bob_id]
        self.assertEqual((st["counted"], st["reasons"]), (False, ["contested"]))
        st = population(self.store, dataset="test", policy={"exclude_contested": False})["entries"][bob_id]
        self.assertEqual((st["counted"], st["flags"]), (True, ["contested"]))
        others = [s for k, s in population(self.store, dataset="test")["entries"].items() if k != bob_id and "inactive" not in s["reasons"]]
        self.assertTrue(all(s["counted"] for s in others))

    def test_decision_meme_joueur_avec_ecart_conteste(self):
        run_import(self.store, self.index, doc(matches=[]))
        run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                   entries=[{"player": "Alice M.", "rank": 1, "record": "3-1"}]))
        r = pending(self.store, "entry")[0]
        d = decide(self.store, r["id"], "same", by="ctk")
        self.assertTrue(d["conflicts"])
        for c in d["conflicts"]:
            disp = self.store.get("disputes", c["dispute_id"])
            self.assertEqual(disp["status"], "open")
            self.assertEqual(disp["origin"], {"merge": d["merge_id"]})
            self.assertIn(disp["id"], self.store.get("entries", c["entry"])["disputes"])
        self.assertEqual(check(self.store, self.index), [])

    def test_conflit_dans_un_meme_fichier(self):
        d = doc(matches=[], entries=[{"player": "Bob", "rank": 2}, {"player": "bob", "rank": 5}])
        rep = run_import(self.store, self.index, d)
        c = rep["conflicts"][0]
        self.assertEqual(self.store.get("disputes", c["dispute_id"])["origin"], {"import_run": rep["run_id"]})

    def test_aucun_conflit_ne_disparait(self):
        rep = self.conflict_setup()
        self.assertTrue(rep["conflicts"])
        for c in rep["conflicts"]:
            self.assertIn("dispute_id", c)
            self.assertIsNotNone(self.store.get("disputes", c["dispute_id"]))
        n = len(self.store.all("disputes"))
        unmerge(self.store, rep["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertEqual(len(self.store.all("disputes")), n)                   # rien n'est supprimé
        for c in rep["conflicts"]:
            d = self.store.get("disputes", c["dispute_id"])
            self.assertEqual(d["status"], "cancelled")
            self.assertEqual(d["history"][-1]["event"], "cancelled")
        self.assertEqual(check(self.store, self.index), [])

    def test_annulation_refusee_apres_resolution(self):
        rep = self.conflict_setup()
        resolve(self.store, rep["conflicts"][0]["dispute_id"], "keep", by="ctk")
        with self.assertRaises(UnmergeRefused) as cm:
            unmerge(self.store, rep["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertTrue(any("tranchée depuis" in p for p in cm.exception.problems))

    def test_integrite_detecte_une_marque_manquante(self):
        rep = self.conflict_setup()
        bob = self.store.get("entries", rep["conflicts"][0]["entry"])
        bob["disputes"] = []
        self.assertTrue(any("non marquée" in e for e in check(self.store, self.index)))

    def test_cli_disputes_resolve(self):
        rep = self.conflict_setup()
        self.store.save()
        db = self.store.root
        self.assertEqual(cli.main(["--db", db, "disputes"]), 0)
        did = rep["conflicts"][0]["dispute_id"]
        self.assertEqual(cli.main(["--db", db, "resolve", did, "keep", "--by", "ctk"]), 0)
        self.assertEqual(Store(db).get("disputes", did)["status"], "resolved")
        self.assertEqual(cli.main(["--db", db, "resolve", did, "keep", "--by", "ctk"]), 2)


# ==================================================================== C7 =================
class C7TracabiliteTests(TmpMixin, unittest.TestCase):
    def test_empreinte_conservee(self):
        ix = CardIndex.load(os.path.join(FIX, "cards.json"), os.path.join(FIX, "en_cards.json"))
        rep = run_import(self.store, ix, doc())
        cb = self.store.get("import_runs", rep["run_id"])["card_base"]
        self.assertEqual(cb, ix.base_info())
        self.assertEqual(len(cb["file_sha256"]), 64)
        self.assertEqual(len(cb["en_file_sha256"]), 64)
        self.assertEqual(cb["cards"], 24)

    def test_ckey_conserve(self):
        run_import(self.store, self.index, doc())
        for d in self.store.all("decklists"):
            for c in d["cards"]:
                self.assertEqual(c["ckey"], self.index.ckey_of(c["card_id"]))

    def test_import_reproductible(self):
        outs = []
        for _ in range(2):
            tmp = tempfile.mkdtemp()
            s = new_store(tmp)
            run_import(s, CardIndex.load(os.path.join(FIX, "cards.json")), doc(), now="2026-12-09")
            s.save()
            outs.append({f: open(os.path.join(s.root, f), "rb").read() for f in sorted(os.listdir(s.root))})
            shutil.rmtree(tmp)
        self.assertEqual(outs[0], outs[1])

    def altered_index(self, rename=None, drop=None, cost=None):
        with open(os.path.join(FIX, "cards.json"), encoding="utf-8") as f:
            data = json.load(f)
        cards = []
        for c in data["cards"]:
            c = dict(c)
            key = f"{c['setCode']}-{c['number']}" if not c.get("promoGrouping") else f"{c['promoGrouping']}-{c['number']}"
            if drop and key == drop:
                continue
            if rename and key == rename[0]:
                c["name"], c["version"] = rename[1], ""
            if cost and key == cost:
                c["cost"] = (c.get("cost") or 0) + 1
            cards.append(c)
        return CardIndex(cards)

    def test_divergence_detectee(self):
        run_import(self.store, self.index, doc())
        later = self.altered_index(rename=("1-1", "Carte Renumérotée"))
        dv = [d for d in divergences(self.store, later) if d["kind"] == "remapped"]
        self.assertEqual({(d["card_id"], d["stored"], d["current"]) for d in dv},
                         {("1-1", "ariel sur des jambes humaines", "carte renumérotée")})
        errs = check(self.store, later)
        self.assertTrue(any("divergence de la base de cartes" in e for e in errs))
        gone = self.altered_index(drop="1-2")
        self.assertTrue(any(d["kind"] == "missing" for d in divergences(self.store, gone)))

    def test_pas_de_remappage_silencieux_a_l_import(self):
        run_import(self.store, self.index, doc())
        before = state(self.store)
        later = self.altered_index(rename=("1-1", "Carte Renumérotée"))
        d = doc(collected_at="2026-12-10", tournament={"name": "Autre tournoi", "date": "2026-12-20"},
                entries=[{"player": "Zed", "rank": 1, "deck": deck().replace("Ariel - Sur des jambes humaines", "Carte Renumérotée")}],
                matches=[])
        with self.assertRaises(ImportError_) as cm:
            run_import(self.store, later, d)
        self.assertIn("aucun remappage silencieux", str(cm.exception))
        self.assertEqual(state(self.store), before)

    def test_empreinte_d_identite(self):
        a = CardIndex.load(os.path.join(FIX, "cards.json")).identity_sha256
        self.assertEqual(self.altered_index(cost="1-1").identity_sha256, a)          # un coût ne change pas le sens
        self.assertNotEqual(self.altered_index(rename=("1-1", "Autre")).identity_sha256, a)

    def test_anciennes_donnees_lisibles(self):
        run_import(self.store, self.index, doc())
        for d in self.store.all("decklists"):                 # format d'avant le lot 2
            for c in d["cards"]:
                c.pop("ckey")
            d.pop("issues")
        for e in self.store.all("entries"):
            e.pop("deck_validation")
        run = self.store.all("import_runs")[0]
        run.pop("card_base")
        self.store.save()
        s2 = Store(self.store.root)
        self.assertEqual(check(s2, self.index), [])
        self.assertTrue(all(d["kind"] == "no_snapshot" for d in divergences(s2, self.index)))
        alice = next(e for e in s2.all("entries") if e["rank"] == 1)
        st = entry_status(s2, alice)
        self.assertTrue(st["counted"])
        self.assertFalse(st["deck_usable"])                   # jamais présumée conforme


# ==================================================================== S5 =================
class S5DoublonsTests(TmpMixin, unittest.TestCase):
    def anon_twice(self):
        os.environ.pop("META_PSEUDO_KEY")
        run_import(self.store, self.index, doc(matches=[]), anonymous=True)
        return run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[]), anonymous=True)

    def test_participations_certaines_comptent_normalement(self):
        run_import(self.store, self.index, doc(matches=[]))
        run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                   entries=[{"player": "Dan", "rank": 4}, {"player": "Alice Martin", "rank": 1}]))
        s = summary(population(self.store, dataset="test"))
        self.assertEqual(s["entries_counted"], 4)

    def test_participation_suspecte_pas_comptee_deux_fois(self):
        self.anon_twice()
        s = summary(population(self.store, dataset="test"))
        self.assertEqual(len([e for e in self.store.all("entries") if e["status"] == "active"]), 6)  # conservées
        self.assertEqual(s["entries_counted"], 3)
        self.assertEqual(s["entries_excluded_by_reason"]["possible_duplicate"], 3)
        flagged = summary(population(self.store, dataset="test", policy={"exclude_possible_duplicates": False}))
        self.assertEqual(flagged["entries_counted"], 6)

    def test_validation_retablit_le_comptage(self):
        self.anon_twice()
        rs = pending(self.store, "entry")
        decide(self.store, rs[0]["id"], "same", by="ctk")
        decide(self.store, rs[1]["id"], "distinct", by="ctk")
        s = summary(population(self.store, dataset="test"))
        # 3 d'origine + 1 jugée distincte ; 1 réunie (absorbée) ; 1 encore en attente
        self.assertEqual(s["entries_counted"], 4)
        self.assertEqual(s["entries_excluded_by_reason"], {"inactive": 1, "possible_duplicate": 1})

    def test_historique_intact(self):
        rep = self.anon_twice()
        r = pending(self.store, "entry")[0]
        d = decide(self.store, r["id"], "same", by="ctk")
        absorbed = self.store.get("entries", r["entry_id"])
        self.assertEqual(absorbed["status"], "merged")
        self.assertEqual(absorbed["history"][-1]["event"], "absorbed_into")
        self.assertEqual(self.store.get("reviews", r["id"])["history"][-1]["event"], "decided")
        unmerge(self.store, d["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertEqual(self.store.get("entries", r["entry_id"])["status"], "active")
        rv = self.store.get("reviews", r["id"])
        self.assertEqual(rv["status"], "pending")                                     # le doute revient
        self.assertEqual([h["event"] for h in rv["history"]][-3:], ["decided", "unmerge", "reopened"])
        self.assertEqual(rv["history"][-1]["previous"]["decision"], "same")           # décision gardée
        self.assertFalse(population(self.store, dataset="test")["entries"][r["entry_id"]]["counted"])  # de nouveau exclue

    def test_cli_population(self):
        self.anon_twice()
        self.store.save()
        self.assertEqual(cli.main(["--db", self.store.root, "population", "--dataset", "test"]), 0)


if __name__ == "__main__":
    unittest.main()
