"""Étape 1, palier B : registre des indicateurs (B6) et listes blanches (B7).
Référence : export figé stats/sources/cahier-rev84-listes.json (cahier rev 84)."""
import copy
import json
import os
import re
import unittest

from meta.engine.stats import grid as G
from meta.engine.stats import registry as R
from meta.engine.stats import whitelist as W
from meta.engine.stats.reliability import evaluate
from meta.engine.tests.test_fiabilite import Base, canon_sha, fixture

NO_ROW = {"meta.tournaments", "meta.players", "meta.coverage", "meta.unclassified_share", "meta.ink_share",
          "deck.copies", "deck.core", "deck.flex", "deck.variants", "deck.curve", "arch.assignment",
          "arch.definition", "arch.unclassified", "arch.proposals", "arch.stability", "matchup.games",
          "matchup.coverage", "evo.emergence", "evo.retired", "evo.core_drift"}
ID_RE = re.compile(r"\b(?:meta|deck|arch|matchup|perf|evo)\.[a-z_]+")


class RegistreTests(unittest.TestCase):
    def setUp(self):
        self.r, self.g = R.load(), G.load()
        self.fx = fixture("cahier-rev84-listes.json")

    def test_export_fige_et_empreinte(self):
        self.assertEqual(self.fx["revision"], 84)
        self.assertEqual(self.r.data["export_sha256"], canon_sha(self.fx))

    def test_aucun_identifiant_invente(self):
        from_text = {m for mod in self.fx["modules"] for ln in mod["lines"] for m in ID_RE.findall(ln)}
        self.assertEqual(set(self.r.by_id), from_text)
        self.assertEqual(len(self.r.by_id), 41)
        for iid, i in self.r.by_id.items():
            mod = next(m for m in self.fx["modules"] if m["module"] == i["module"])
            self.assertTrue(any(iid in ln for ln in mod["lines"]), iid)

    def test_vingt_identifiants_sans_ligne_non_publiables(self):
        no_row = {i for i in self.r.by_id if self.r.effective_status(i, self.g) == "non_publiable"}
        self.assertEqual(no_row, NO_ROW)
        self.assertEqual(len(no_row), 20)

    def test_statuts_seulement_quand_le_cahier_les_ecrit(self):
        st = {i: x["status_module"] for i, x in self.r.by_id.items()}
        self.assertEqual({i for i, s in st.items() if s == "exploratoire"},
                         {"matchup.estimated", "matchup.ev_modeled", "perf.top_cut", "perf.card_association"})
        self.assertEqual(st["perf.gwr"], "publiable")                    # « est publiable mais jamais transmis au Coach »
        for i, x in self.r.by_id.items():
            if x["module"] in (1, 2, 3, 6):
                self.assertIsNone(st[i], i)                              # ligne « Indicateurs : » sans statut
        self.assertEqual(self.r.effective_status("evo.slope", self.g), "exploratoire")   # par la ligne 19
        self.assertEqual(self.r.effective_status("perf.wr[A]", self.g), "publiable")    # sans les crochets
        self.assertIsNone(self.r.effective_status("perf.inconnu", self.g))

    def test_listes_blanches_tirees_du_texte(self):
        rows = {r[0]: r[1] for r in self.fx["whitelists"]["rows"]}
        for key, reader in (("coach", "Coach"), ("meta_evolution", "Meta Evolution")):
            self.assertEqual(self.r.whitelists[key], ID_RE.findall(re.sub(r"\([^)]*\)", "", rows[reader])))
        self.assertEqual(len(self.r.whitelists["coach"]), 14)
        self.assertEqual(len(self.r.whitelists["meta_evolution"]), 5)
        self.assertEqual(self.r.conditions["coach"]["perf.wr"], "toujours avec perf.pilot_level")
        self.assertEqual(self.r.conditions["coach"]["matchup.ev_observed"], "u ≤ 0,10")
        self.assertEqual(self.r.never_ids, {"perf.card_association", "matchup.estimated", "matchup.ev_modeled",
                                            "perf.top_cut", "perf.gwr"})
        self.assertEqual(self.r.never_categories, {"comparaisons_variantes", "series_intra_periode"})
        self.assertEqual(self.r.never_levels, {"anecdotique"})
        self.assertEqual([n["texte"] for n in self.r.data["never"]],
                         [x.strip() for x in self.fx["never"].split(" : ", 1)[1].rstrip(".").split(", ")])

    def test_controle_croise(self):
        self.assertEqual(self.r.cross_check(self.g), [])
        for inject, msg in (("perf.gwr", "liste « jamais »"), ("matchup.estimated", "seulement exploratoire"),
                            ("perf.inconnu", "absent des listes publiables")):
            bad = copy.copy(self.r)
            bad.whitelists = {k: list(v) for k, v in self.r.whitelists.items()}
            bad.whitelists["coach"].append(inject)
            self.assertTrue(any(msg in x for x in bad.cross_check(self.g)), inject)


class AccesTests(Base):
    def make(self, iid, answers, **over):
        return evaluate(self.draft(iid=iid, answers=answers, **over), self.prep)["indicator"]

    def share(self, **over):
        return self.make("meta.share[demo]", {"L07.refus.1": False, "L07.refus.2": False, "L07.remarque": False},
                         **over)

    def test_cinq_identifiants_du_coach_inaccessibles(self):
        cases = {"deck.core[A]": ({}, "sans_ligne_de_grille"),
                 "evo.emergence[p1]": ({}, "sans_ligne_de_grille"),
                 "perf.compare[A][B]": ({"L12.refus.1": False}, "methode_non_disponible"),
                 "evo.delta[A][p1→p2]": ({"L18.refus.1": False, "L18.refus.2": False}, "methode_non_disponible"),
                 "evo.slope[A]": ({}, "exploratoire")}
        for iid, (ans, why) in cases.items():
            ind = self.make(iid, ans, components=["faible", "faible"])
            self.assertEqual(W.access("coach", ind), (False, why), iid)

    def test_publiable_faible_lisible(self):
        ind = self.share()
        self.assertEqual(ind["reliability"]["level"], "faible")
        self.assertEqual(W.access("coach", ind), (True, None))
        self.assertEqual(W.access("meta_evolution", ind), (True, None))

    def test_anecdotique_jamais_au_coach(self):
        ind = self.share(effectif_minimum=10)
        self.assertEqual(ind["reliability"]["level"], "anecdotique")
        self.assertEqual(W.access("coach", ind), (False, "anecdotique"))
        self.assertEqual(W.access("meta_evolution", ind), (False, "anecdotique"))

    def test_liste_jamais_et_hors_liste(self):
        gwr = self.make("perf.gwr[A]", {"L03.refus.1": False}, effectif_minimum=120)
        self.assertEqual(gwr["status"], "publiable")
        self.assertEqual(W.access("coach", gwr), (False, "liste_jamais"))
        cons = self.make("deck.consensus[A]", {"L15.refus.2": False}, effectif_minimum=40)
        self.assertEqual(W.access("coach", cons), (False, "hors_liste_blanche"))
        with self.assertRaises(ValueError):
            W.access("appli", cons)

    def test_perf_wr_toujours_avec_perf_pilot_level(self):
        """perf.pilot_level : complément obligatoire de perf.wr, jamais indicateur autorisé du Coach."""
        wr = self.make("perf.wr[A]", {}, effectif_minimum=60)
        pl = self.make("perf.pilot_level[A]", {}, effectif_minimum=60)
        pl_other = self.make("perf.pilot_level[B]", {}, effectif_minimum=60)
        self.assertEqual((wr["reliability"]["level"], pl["reliability"]["level"]), ("faible", "faible"))
        self.assertNotIn("perf.pilot_level", R.load().whitelists["coach"])          # pas sur la liste
        self.assertEqual(W.access("coach", pl), (False, "hors_liste_blanche"))     # jamais autorisé seul

        out = W.select("coach", [wr, pl])
        self.assertEqual([i["id"] for i in out["autorises"]], ["perf.wr[A]"])     # pilot_level hors autorisés
        self.assertEqual({k: v["id"] for k, v in out["complements"].items()}, {"perf.wr[A]": "perf.pilot_level[A]"})
        self.assertEqual(out["refus"], [("perf.pilot_level[A]", "hors_liste_blanche")])

        out = W.select("coach", [wr])                                              # complément absent
        self.assertEqual((out["autorises"], out["complements"]), ([], {}))
        self.assertEqual(out["refus"], [("perf.wr[A]", "complement_obligatoire_absent")])
        out = W.select("coach", [wr, pl_other])                                    # autre sujet
        self.assertEqual((out["autorises"], out["complements"]), ([], {}))
        weak = self.make("perf.pilot_level[A]", {}, effectif_minimum=60,                  # diversité sous F
                         sample=self.sample(G_T_eff="3"))
        self.assertEqual(weak["reliability"]["level"], "anecdotique")
        self.assertEqual(W.select("coach", [wr, weak])["autorises"], [])
        refused = self.make("perf.pilot_level[A]", {}, effectif_minimum=10)       # < 15 matchs hors A : refus
        self.assertEqual(refused["refusal"]["code"], "condition_de_ligne")
        self.assertEqual(W.select("coach", [wr, refused])["autorises"], [])
        other_scope = dict(pl, scope=dict(pl["scope"], period_id="autre"))         # autre périmètre
        self.assertEqual(W.select("coach", [wr, other_scope])["autorises"], [])
        out = W.select("coach", [pl])                                              # jamais transmis seul
        self.assertEqual((out["autorises"], out["complements"]), ([], {}))

        out = W.select("meta_evolution", [wr])                                     # pas de complément exigé
        self.assertEqual(([i["id"] for i in out["autorises"]], out["complements"]), (["perf.wr[A]"], {}))

if __name__ == "__main__":
    unittest.main()
