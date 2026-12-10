"""Tests du lot de corrections 1 (audit de l'étape 1) :
C1 rapprochement des tournois, C2 annulation des fusions, C3 participations anonymes,
C4 reconnaissance des joueurs."""
import copy
import json
import os
import unittest

from meta.engine import cli, identities
from meta.engine.dedup import best_match, match_level, name_analysis, name_similarity
from meta.engine.identities import IdentityError
from meta.engine.importer import run_import
from meta.engine.integrity import check
from meta.engine.merge import MergeError, UnmergeRefused, merge_tournaments, unmerge
from meta.engine.pseudo import normalize_player, pseudonym
from meta.engine.review import decide, pending
from meta.engine.store import TABLES, Store, dumps
from meta.engine.tests.helpers import FIX, KEY, TmpMixin, doc

K = KEY.encode()


def T(**k):
    base = {"name": "Coupe des Lanternes Etoilees", "date": "2026-12-06", "format": "core", "players": 16,
            "organizer": "Boutique Test", "country": "FR", "external_ids": {}}
    base.update(k)
    return base


def functional(store, tables=("tournaments", "entries", "matches", "unresolved", "decklists", "identity_links")):
    """État des données sans les historiques (qui s'enrichissent à chaque opération)."""
    out = {}
    for t in tables:
        recs = []
        for r in store.all(t):
            r = copy.deepcopy(r)
            r.pop("history", None)
            recs.append(dumps(r))
        out[t] = recs
    return out


def act(store, table, tid=None):
    return [r for r in store.all(table) if r.get("status", "active") == "active" and (tid is None or r["tournament_id"] == tid)]


# =============================================================== C1 ====================
class C1NomsTests(unittest.TestCase):
    def test_tournoi_lorcana_lorcana_tournament(self):
        a = name_analysis("Tournoi Lorcana", "Lorcana Tournament")
        self.assertFalse(a["evidence"])
        self.assertEqual(a["similarity"], 0.0)
        lvl, _, why = match_level(T(name="Tournoi Lorcana", organizer=None), T(name="Lorcana Tournament", organizer=None))
        self.assertIsNone(lvl)                                     # ni fusion, ni demande : aucune preuve
        lvl, _, why = match_level(T(name="Tournoi Lorcana"), T(name="Lorcana Tournament"))
        self.assertEqual(lvl, "uncertain")                         # même organisateur, même jour : humain
        self.assertTrue(any("nom générique" in w for w in why))

    def test_weekly_weekly_cergy(self):
        self.assertEqual(name_similarity("Weekly", "Weekly Cergy"), 0.0)
        lvl, _, _ = match_level(T(name="Weekly", organizer=None, players=None), T(name="Weekly Cergy", organizer=None, players=None))
        self.assertIsNone(lvl)
        lvl, _, _ = match_level(T(name="Weekly"), T(name="Weekly Cergy"))
        self.assertEqual(lvl, "uncertain")

    def test_pas_d_inclusion_pour_un_seul_mot(self):
        self.assertLess(name_similarity("Lanternes", "Lanternes Cergy"), 0.8)
        lvl, _, _ = match_level(T(name="Lanternes", date="2026-12-07"), T(name="Lanternes Cergy"))
        self.assertNotIn(lvl, ("certain", "probable"))
        self.assertEqual(name_similarity("Lanternes Etoilees", "Coupe Lanternes Etoilees Cergy"), 0.9)  # 2 mots : admis

    def test_boutique_a_boutique_b(self):
        a = name_analysis("Lorcana @ Boutique A", "Lorcana @ Boutique B")
        self.assertTrue(a["conflict"])
        self.assertFalse(a["evidence"])
        lvl, _, _ = match_level(T(name="Lorcana @ Boutique A", organizer=None), T(name="Lorcana @ Boutique B", organizer=None))
        self.assertIsNone(lvl)
        lvl, _, why = match_level(T(name="Lanternes Etoilees Paris"), T(name="Lanternes Etoilees Lyon"))
        self.assertEqual(lvl, "uncertain")
        self.assertTrue(any("contradictoires" in w for w in why))

    def test_meme_nom_deux_pays(self):
        lvl, _, why = match_level(T(country="FR"), T(country="BE"))
        self.assertEqual(lvl, "uncertain")
        self.assertTrue(any("pays différents" in w for w in why))

    def test_sans_organisateur_commun_pas_d_automatique(self):
        for org in ((None, None), ("Boutique Test", None), ("Boutique Test", "Autre")):
            lvl, _, why = match_level(T(organizer=org[0]), T(organizer=org[1]))
            self.assertEqual(lvl, "uncertain", org)
            self.assertTrue(any("pas d'organisateur commun" in w for w in why))

    def test_certain_et_probable_restent_possibles(self):
        self.assertEqual(match_level(T(), T(name="coupe des lanternes étoilées !"))[0], "certain")
        self.assertEqual(match_level(T(name="Coupe des Lanternes Etoilees 2026", date="2026-12-07", players=17), T())[0], "probable")
        self.assertEqual(match_level(T(external_ids={"x": "1"}, country="BE", organizer=None), T(external_ids={"x": "1"}))[0], "certain")

    def test_raisons_conservees(self):
        r = best_match(T(country="BE"), [dict(T(), id="t_a", status="active")])
        why = " ".join(r["candidates"][0]["reasons"])
        for frag in ("similarité des noms", "organisateur : common", "pays : different", "écart 0 j", "joueurs : 16 / 16"):
            self.assertIn(frag, why)


class C1ImportTests(TmpMixin, unittest.TestCase):
    def test_candidat_en_attente_jamais_fusionne_automatiquement(self):
        run_import(self.store, self.index, doc(matches=[]))
        r1 = run_import(self.store, self.index, doc(collected_at="2026-12-10", tournament={"date": "2026-12-09"}, matches=[]))
        r2 = run_import(self.store, self.index, doc(collected_at="2026-12-11", matches=[],
                        tournament={"date": "2026-12-09", "name": "Tournoi des Lanternes "}, entries=[{"player": "Dan", "rank": 9}]))
        self.assertIsNone(r2["merge_id"])
        self.assertEqual(r2["tournament_status"], "pending_review")
        cands = {c["id"]: c for c in r2["review"]["candidates"]}
        self.assertIn(r1["tournament_id"], cands)
        self.assertTrue(any("en attente" in w for w in cands[r1["tournament_id"]]["reasons"]))
        self.assertEqual(check(self.store, self.index), [])

    def test_cas_de_l_audit_pas_de_fusion_automatique(self):
        run_import(self.store, self.index, doc(tournament={"name": "Tournoi Lorcana", "organizer": None}, matches=[]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                         tournament={"name": "Lorcana Tournament", "organizer": "Autre boutique", "country": "BE"},
                         entries=[{"player": "Zoé", "rank": 1}]))
        self.assertIsNone(rep["merge_id"])
        self.assertEqual(rep["counts"]["tournaments_merged"], 0)
        self.assertEqual(len(act(self.store, "tournaments")), 2)

    def test_meme_nom_deux_pays_en_attente(self):
        run_import(self.store, self.index, doc(tournament={"name": "Coupe des Lanternes Etoilees"}, matches=[]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                         tournament={"name": "Coupe des Lanternes Etoilees", "country": "BE"}))
        self.assertEqual(rep["tournament_status"], "pending_review")
        self.assertTrue(any("pays différents" in w for w in rep["review"]["candidates"][0]["reasons"]))


# =============================================================== C2 ====================
class C2Base(TmpMixin, unittest.TestCase):
    def manual_merge(self, d2_over=None):
        """Import 1, import 2 incertain (3 jours), fusion manuelle. Retourne (rep2, review décidée)."""
        run_import(self.store, self.index, doc(), now="2026-12-09")
        over = {"collected_at": "2026-12-10", "tournament": {"date": "2026-12-09"}}
        over.update(d2_over or {})
        rep = run_import(self.store, self.index, doc(**over), now="2026-12-10")
        self.before_merge = functional(self.store)
        self.assertEqual(check(self.store, self.index), [])
        r = decide(self.store, rep["review"]["id"], "merge", by="ctk", now="2026-12-11")
        self.assertEqual(check(self.store, self.index), [])
        # copie de la décision : l'annulation rouvre la demande (correction 1), la décision
        # précédente part alors dans son historique
        return rep, dict(r)

    def assertRestored(self, src_id):
        after = functional(self.store)
        before = self.before_merge
        for t in ("entries", "matches", "unresolved", "decklists", "identity_links"):
            self.assertEqual(after[t], before[t], t)
        bt = {json.loads(x)["id"]: json.loads(x) for x in before["tournaments"]}
        at = {json.loads(x)["id"]: json.loads(x) for x in after["tournaments"]}
        # correction 1 : statut exact d'avant la fusion (fusion manuelle : de nouveau en attente)
        self.assertEqual(at[src_id]["status"], "pending_review")
        self.assertEqual(at, bt)
        self.assertEqual(check(self.store, self.index), [])


class C2AnnulationTests(C2Base):
    def test_fusion_puis_annulation_simple(self):
        rep, r = self.manual_merge({"entries": [{"player": "Dan", "rank": 4}], "matches": []})
        g = unmerge(self.store, r["merge_id"], by="ctk", reason="tournois différents", now="2026-12-12", integrity=check)
        self.assertEqual(g["status"], "undone")
        self.assertRestored(rep["tournament_id"])
        self.assertEqual(self.store.get("merges", r["merge_id"])["undo_reason"], "tournois différents")  # conservée

    def test_fusion_avec_participations(self):
        entries = [{"player": "Alice Martin", "rank": 2, "record": "3-1"}, {"player": "Dan", "rank": 5}]
        rep, r = self.manual_merge({"entries": entries, "matches": []})
        alice = next(e for e in act(self.store, "entries") if e["rank"] == 1)
        self.assertEqual(len(alice["sources"]), 2)
        unmerge(self.store, r["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertRestored(rep["tournament_id"])
        alice = self.store.get("entries", alice["id"])
        self.assertEqual(len(alice["sources"]), 1)
        self.assertEqual([h["event"] for h in alice["history"]][-2:], ["absorbed_entry", "unmerge"])  # historique gardé

    def test_fusion_avec_matchs_et_doublons(self):
        rep, r = self.manual_merge()            # 4 matchs identiques des deux côtés
        g = self.store.get("merges", r["merge_id"])
        self.assertEqual((g["stats"]["matches_absorbed"], g["stats"]["entries_absorbed"]), (4, 3))
        unmerge(self.store, r["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertRestored(rep["tournament_id"])
        self.assertEqual(len(act(self.store, "matches")), 8)
        self.assertEqual(len(act(self.store, "entries")), 6)

    def test_fusion_avec_conflits(self):
        rep, r = self.manual_merge({"matches": [{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "loss", "games": [0, 2]}]})
        self.assertTrue(any(c["field"] == "match.result" for c in r["conflicts"]))
        unmerge(self.store, r["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertRestored(rep["tournament_id"])
        self.assertTrue(self.store.get("merges", r["merge_id"])["conflicts"])     # journal des conflits conservé

    def test_annulation_d_une_fusion_automatique(self):
        run_import(self.store, self.index, doc(), now="2026-12-09")
        before = functional(self.store)
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10",
                         entries=doc()["entries"] + [{"player": "Dan", "rank": 4}]), now="2026-12-10")
        self.assertIsNotNone(rep["merge_id"])
        unmerge(self.store, rep["merge_id"], by="ctk", reason="erreur", integrity=check)
        after = functional(self.store)
        for t in ("decklists",):
            self.assertTrue(set(before[t]) <= set(after[t]))
        orig = {json.loads(x)["id"]: json.loads(x) for x in before["entries"]}
        for e in self.store.all("entries"):
            if e["id"] in orig:
                e2 = copy.deepcopy(e)
                e2.pop("history")
                o = copy.deepcopy(orig[e["id"]])
                o.pop("history", None)
                self.assertEqual(e2, o)
        imported = self.store.get("tournaments", rep["imported_as"])
        self.assertEqual(imported["status"], "active")
        self.assertEqual(len(act(self.store, "entries", imported["id"])), 4)
        self.assertEqual(len(act(self.store, "matches", imported["id"])), 4)
        self.assertEqual(check(self.store, self.index), [])

    def test_annulation_apres_un_nouvel_import_sans_lien(self):
        rep, r = self.manual_merge({"entries": [{"player": "Dan", "rank": 4}], "matches": []})
        dst = r["target"]
        # import ultérieur : nouveau joueur uniquement, fusionné automatiquement dans la cible
        rep3 = run_import(self.store, self.index, doc(collected_at="2026-12-12", matches=[],
                          entries=[{"player": "Eve", "rank": 6}]), now="2026-12-12")
        self.assertIsNotNone(rep3["merge_id"])
        unmerge(self.store, r["merge_id"], by="ctk", reason="erreur", integrity=check)
        eve = [e for e in act(self.store, "entries", dst) if e["rank"] == 6]
        self.assertEqual(len(eve), 1)                                # données ajoutées après : conservées
        self.assertEqual(self.store.get("merges", rep3["merge_id"])["status"], "applied")
        self.assertEqual(check(self.store, self.index), [])

    def test_annulation_refusee_si_donnees_modifiees_depuis(self):
        rep, r = self.manual_merge({"entries": [{"player": "Alice Martin", "rank": 1}], "matches": []})
        snap = functional(self.store)
        # import ultérieur qui touche Alice (réunie par la fusion)
        run_import(self.store, self.index, doc(collected_at="2026-12-12", matches=[],
                   entries=[{"player": "Alice Martin", "rank": 1, "record": "4-0"}]), now="2026-12-12")
        snap = functional(self.store)
        with self.assertRaises(UnmergeRefused) as cm:
            unmerge(self.store, r["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertTrue(any("modifié depuis la fusion" in p for p in cm.exception.problems))
        self.assertEqual(functional(self.store), snap)               # rien n'a bougé
        self.assertEqual(self.store.get("merges", r["merge_id"])["status"], "applied")

    def test_annulation_refusee_si_un_match_recent_reference_une_participation_deplacee(self):
        rep, r = self.manual_merge({"entries": [{"player": "Dan", "rank": 4}], "matches": []})
        run_import(self.store, self.index, doc(collected_at="2026-12-12", entries=[],
                   matches=[{"round": 6, "a": "Dan", "b": "Bob", "result": "win"}]), now="2026-12-12")
        with self.assertRaises(UnmergeRefused) as cm:
            unmerge(self.store, r["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertTrue(any("ajouté après la fusion" in p or "modifié depuis" in p for p in cm.exception.problems))

    def test_annulations_en_chaine_dans_l_ordre(self):
        rep, r = self.manual_merge({"entries": [{"player": "Dan", "rank": 4}], "matches": []})
        dst = self.store.get("tournaments", r["target"])
        # la cible est elle-même fusionnée dans un autre tournoi (validation manuelle)
        run_import(self.store, self.index, doc(collected_at="2026-12-12", tournament={"name": "Grand Prix Etoile", "date": "2026-12-20"}, matches=[]))
        other = next(t for t in act(self.store, "tournaments") if t["name"] == "Grand Prix Etoile")
        g2 = merge_tournaments(self.store, dst["id"], other["id"], level="manual", score=None, reasons=["test"], by="ctk")
        with self.assertRaises(UnmergeRefused) as cm:
            unmerge(self.store, r["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertTrue(any("annuler d'abord" in p for p in cm.exception.problems))
        unmerge(self.store, g2["id"], by="ctk", reason="erreur", integrity=check)
        unmerge(self.store, r["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertEqual(check(self.store, self.index), [])

    def test_double_annulation_et_parametres(self):
        rep, r = self.manual_merge({"matches": []})
        with self.assertRaises(MergeError):
            unmerge(self.store, r["merge_id"], by="", reason="x")
        with self.assertRaises(MergeError):
            unmerge(self.store, "g_inconnu", by="ctk", reason="x")
        unmerge(self.store, r["merge_id"], by="ctk", reason="erreur")
        with self.assertRaises(UnmergeRefused):
            unmerge(self.store, r["merge_id"], by="ctk", reason="erreur")

    def test_integrite_verifiee_avant_et_apres(self):
        rep, r = self.manual_merge({"matches": []})
        snap = functional(self.store)
        bad = act(self.store, "matches")[0]
        self.store.put("matches", dict(bad, id="m_copie"))            # données incohérentes
        with self.assertRaises(UnmergeRefused) as cm:
            unmerge(self.store, r["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertTrue(any("avant l'annulation" in p for p in cm.exception.problems))
        del self.store.t["matches"]["m_copie"]
        self.assertEqual(functional(self.store), snap)

    def test_fusion_sans_journal_refusee(self):
        rep, r = self.manual_merge({"matches": []})
        del self.store.get("merges", r["merge_id"])["log"]
        with self.assertRaises(UnmergeRefused) as cm:
            unmerge(self.store, r["merge_id"], by="ctk", reason="erreur")
        self.assertIn("avant la journalisation", cm.exception.problems[0])

    def test_annulation_sur_disque_et_cli(self):
        rep, r = self.manual_merge({"matches": []})
        self.store.save()
        self.assertEqual(cli.main(["--db", self.store.root, "unmerge", r["merge_id"], "--by", "ctk", "--reason", "erreur"]), 0)
        s2 = Store(self.store.root)
        self.assertEqual(s2.get("merges", r["merge_id"])["status"], "undone")
        self.assertEqual(check(s2, self.index), [])
        self.assertEqual(cli.main(["--db", self.store.root, "unmerge", r["merge_id"], "--by", "ctk", "--reason", "x"]), 2)


# =============================================================== C3 ====================
class C3Tests(TmpMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.anon_doc = doc(matches=[])

    def test_imports_anonymes_jamais_fusionnes_automatiquement(self):
        os.environ.pop("META_PSEUDO_KEY")
        run_import(self.store, self.index, self.anon_doc, anonymous=True)
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[]), anonymous=True)
        self.assertIsNotNone(rep["merge_id"])                          # même tournoi (certain)
        es = act(self.store, "entries", rep["tournament_id"])
        self.assertEqual(len(es), 6)                                   # rien de fusionné sans preuve
        flagged = [e for e in es if e.get("possible_duplicate_review")]
        self.assertEqual(len(flagged), 3)
        self.assertEqual(len(pending(self.store, "entry")), 3)
        self.assertEqual(rep["counts"]["possible_duplicates"], 3)
        self.assertEqual(check(self.store, self.index), [])

    def test_ex_aequo_meme_liste_joueurs_differents(self):
        run_import(self.store, self.index, doc(matches=[], entries=[{"player": "Alice Martin", "rank": 3, "deck": "4 Lanterne"}]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                         entries=[{"player": "Bob", "rank": 3, "deck": "4 Lanterne"}]))
        es = act(self.store, "entries", rep["tournament_id"])
        self.assertEqual(len(es), 2)                                   # deux joueurs distincts conservés
        r = pending(self.store, "entry")[0]
        self.assertIn("pseudonymes différents", r["candidates"][0]["reasons"])
        decide(self.store, r["id"], "distinct", by="ctk")
        self.assertEqual(len(act(self.store, "entries", rep["tournament_id"])), 2)
        self.assertFalse(self.store.all("identity_links"))

    def test_meme_fichier_ex_aequo_anonymes_distincts(self):
        os.environ.pop("META_PSEUDO_KEY")
        d = doc(matches=[], entries=[{"rank": 3, "deck": "4 Lanterne"}, {"rank": 3, "deck": "4 Lanterne"}])
        rep = run_import(self.store, self.index, d, anonymous=True)
        self.assertEqual(rep["counts"]["entries_new"], 2)

    def test_decision_meme_joueur_puis_annulation(self):
        os.environ.pop("META_PSEUDO_KEY")
        run_import(self.store, self.index, self.anon_doc, anonymous=True)
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[]), anonymous=True)
        r = pending(self.store, "entry")[0]
        e_id, target = r["entry_id"], r["candidates"][0]["id"]
        srcs = len(self.store.get("entries", target)["sources"])
        d = decide(self.store, r["id"], "same", by="ctk", target=target)
        self.assertEqual(self.store.get("entries", e_id)["status"], "merged")
        self.assertEqual(len(self.store.get("entries", target)["sources"]), srcs + 1)   # sources conservées
        self.assertEqual(len(act(self.store, "entries", rep["tournament_id"])), 5)
        self.assertEqual(check(self.store, self.index), [])
        unmerge(self.store, d["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertEqual(len(act(self.store, "entries", rep["tournament_id"])), 6)

    def test_identite_etablie_pas_de_double_comptage(self):
        run_import(self.store, self.index, doc(matches=[]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[]))
        self.assertEqual(rep["counts"]["entries_merged"], 3)
        self.assertEqual(len(act(self.store, "entries", rep["tournament_id"])), 3)
        self.assertFalse(pending(self.store, "entry"))


# =============================================================== C4 ====================
class C4NormalisationTests(unittest.TestCase):
    def test_variantes_de_presentation(self):
        ref = pseudonym("Alice Martin", K)
        for v in ("alice.martin", "ALICE_MARTIN", "Alice-Martin", "  alice   martin ", "Alicé Martin", "alice martin ✨", "ａｌｉｃｅ martin"):
            self.assertEqual(pseudonym(v, K), ref, v)

    def test_noms_seulement_ressemblants_distincts(self):
        ref = pseudonym("Alice Martin", K)
        for v in ("Martin Alice", "Alice M.", "Alicia Martin", "Alice Martin2", "A. Martin"):
            self.assertNotEqual(pseudonym(v, K), ref, v)

    def test_normalisation(self):
        self.assertEqual(normalize_player("Chloé  O'Neil-Dupont"), "chloeoneildupont")
        self.assertIsNone(pseudonym("  .. ", K))


class C4IdentitesTests(TmpMixin, unittest.TestCase):
    def test_cas_de_l_audit_alice_martin(self):
        run_import(self.store, self.index, doc(matches=[]))
        d = doc(collected_at="2026-12-10", matches=[])
        d["entries"][0]["player"] = "alice.martin"
        rep = run_import(self.store, self.index, d)
        self.assertEqual(rep["counts"]["entries_new"], 0)
        self.assertEqual(len([e for e in act(self.store, "entries") if e["rank"] == 1]), 1)

    def test_identites_incertaines_restent_distinctes(self):
        run_import(self.store, self.index, doc(matches=[]))
        d = doc(collected_at="2026-12-10", matches=[], entries=[{"player": "Alice M.", "rank": 1}])
        rep = run_import(self.store, self.index, d)
        self.assertEqual(len([e for e in act(self.store, "entries") if e["rank"] == 1]), 2)
        self.assertEqual(len(pending(self.store, "entry")), 1)
        self.assertFalse(self.store.all("identity_links"))

    def test_table_d_equivalences(self):
        pa, pb = pseudonym("Alice Martin", K), pseudonym("Alice M.", K)
        lk = identities.link(self.store, pa, pb, by="ctk", note="même joueuse (vérifié)", now="2026-12-09")
        run_import(self.store, self.index, doc(matches=[]))
        rep = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                         entries=[{"player": "Alice M.", "rank": 1}]))
        self.assertEqual(rep["counts"]["entries_merged"], 1)           # équivalence validée : réunies
        identities.revoke(self.store, lk["id"], by="ctk", reason="erreur", now="2026-12-10")
        canon = identities.resolver(self.store)
        self.assertNotEqual(canon(pa), canon(pb))
        identities.link(self.store, pa, pb, by="ctk", now="2026-12-11")
        rec = self.store.get("identity_links", lk["id"])
        self.assertEqual([h["event"] for h in rec["history"]], ["created", "revoked", "reactivated"])

    def test_decision_meme_joueur_cree_une_equivalence(self):
        run_import(self.store, self.index, doc(matches=[]))
        run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[], entries=[{"player": "Alice M.", "rank": 1}]))
        r = pending(self.store, "entry")[0]
        d = decide(self.store, r["id"], "same", by="ctk")
        lks = self.store.all("identity_links")
        self.assertEqual(len(lks), 1)
        unmerge(self.store, d["merge_id"], by="ctk", reason="erreur", integrity=check)
        self.assertEqual(self.store.all("identity_links")[0]["status"], "revoked")   # historique conservé

    def test_validation_des_equivalences(self):
        p = pseudonym("Bob", K)
        for args in ((p, p), ("Bob", p), (p, "p_123")):
            with self.assertRaises(IdentityError):
                identities.link(self.store, *args, by="ctk")
        with self.assertRaises(IdentityError):
            identities.link(self.store, p, pseudonym("Dan", K), by="")

    def test_aucune_donnee_personnelle(self):
        identities.link(self.store, pseudonym("Alice Martin", K), pseudonym("Alice M.", K), by="ctk")
        run_import(self.store, self.index, doc())
        run_import(self.store, self.index, doc(collected_at="2026-12-10", entries=[{"player": "Alice M.", "rank": 1}, {"player": "Zoé", "rank": 2}]))
        txt = self.db_text().lower()
        for nm in ("alice", "martin", "bob", "chlo", "zoé", "zoe"):
            self.assertNotIn(nm, txt, nm)

    def test_cli_pseudo_link_unlink(self):
        self.store.save()
        db = self.store.root
        pa, pb = pseudonym("Alice Martin", K), pseudonym("Alice M.", K)
        self.assertEqual(cli.main(["--db", db, "pseudo", "alice.martin"]), 0)
        self.assertEqual(cli.main(["--db", db, "link", pa, pb, "--by", "ctk"]), 0)
        lid = Store(db).all("identity_links")[0]["id"]
        self.assertEqual(cli.main(["--db", db, "unlink", lid, "--by", "ctk", "--reason", "erreur"]), 0)
        self.assertEqual(Store(db).get("identity_links", lid)["status"], "revoked")
        self.assertEqual(cli.main(["--db", db, "link", pa, "pas-un-pseudo", "--by", "ctk"]), 2)
        self.assertEqual(cli.main(["--db", db, "merges"]), 0)


if __name__ == "__main__":
    unittest.main()
