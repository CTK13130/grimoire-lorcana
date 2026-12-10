"""Étape 1, palier B : grille de fiabilité (B4) et moteur de fiabilité et de refus (B5).
Référence : cahier rev 84 (export figé stats/sources/cahier-rev84-grille.json) et décisions du
10 décembre (A1 à A9, P1 à P3). Dossiers temporaires « test » ; aucune donnée réelle."""
import hashlib
import json
import os
import re
import unittest
from fractions import Fraction

from meta.engine.importer import run_import
from meta.engine.stats import grid as G
from meta.engine.stats import reliability as REL
from meta.engine.stats import sample as S
from meta.engine.stats.indicator import validate
from meta.engine.stats.keys import archetype_key
from meta.engine.stats.scope import prepare
from meta.engine.tests.helpers import TmpMixin, doc
from meta.engine.tests.test_indicateurs import players, tourn

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "stats", "sources")
EXPECTED_IDS = {1: "perf.wr", 2: "perf.pilot_level", 3: "perf.gwr", 4: "perf.draw_rate", 5: "matchup.observed",
                6: "matchup.estimated", 7: "meta.share", 8: "perf.top_conversion", 9: "perf.percentile",
                10: "perf.top_cut", 11: "perf.variant_wr", 12: "perf.compare", 13: "deck.inclusion",
                14: "deck.lift", 15: "deck.consensus", 16: "meta.diversity", 17: None, 18: "evo.delta",
                19: "evo.slope", 20: "matchup.ev_observed", 21: "matchup.ev_modeled",
                22: "perf.card_association"}                       # rattachement validé le 10 décembre


def canon_sha(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


# ========================================================== B4 : grille ====
class GrilleTests(unittest.TestCase):
    def setUp(self):
        self.g = G.load()
        self.fx = fixture("cahier-rev84-grille.json")

    def test_export_fige_et_empreinte(self):
        self.assertEqual(self.fx["revision"], 84)
        self.assertEqual(len(self.fx["rows"]), 22)
        self.assertEqual(self.fx["header"], ["Indicateur", "Unité et estimateur", "Refus si", "Minimums F / M / B",
                                             "Largeur max F / M / B", "Diversité", "Remarques"])
        self.assertEqual(self.g.data["export_sha256"], canon_sha(self.fx))

    def test_textes_mot_pour_mot(self):
        keys = ("unite", "refus_si", "minimums", "largeur", "diversite", "remarques")
        for n, row in enumerate(self.fx["rows"], 1):
            r = self.g.rows[n]
            self.assertEqual(r["label"], row[0], n)
            self.assertEqual([r["texte"][k] for k in keys], row[1:], n)

    def test_rattachement_valide(self):
        self.assertEqual({n: r["id"] for n, r in self.g.rows.items()}, EXPECTED_IDS)

    def test_chaque_seuil_retrouve_dans_sa_phrase(self):
        def triple(d, suffix=""):
            return " / ".join(str(d[k]) for k in ("F", "M", "B")) + suffix
        for n, r in self.g.rows.items():
            t = r["texte"]
            mn, wd, dv = r["minimums"], r["width"], r["diversity"]
            if mn and mn["kind"] == "effectif":
                self.assertIn(triple(mn), t["minimums"], n)
                self.assertIn(mn["unit"], t["minimums"], n)
            if mn and mn["kind"] == "composants_au_moins_F":
                self.assertIn("au moins F", t["minimums"], n)
            if wd and wd["kind"] == "points":
                self.assertIn(triple(wd, " pts"), t["largeur"], n)
            if wd and wd["kind"] == "log":
                self.assertIn("En log : " + triple(wd), t["largeur"], n)
            if wd and wd["kind"] == "relative":
                self.assertIn(triple(wd, " % de la valeur"), t["largeur"], n)
            if wd and wd["kind"] == "borne_basse":
                self.assertIn("≥ " + triple(wd, " %"), t["largeur"], n)
            if wd and wd["kind"] == "selon_la_part":
                self.assertIn("Part ≥ 10 % : " + triple(wd["part_haute"], " pts"), t["largeur"], n)
                self.assertIn("part < 10 % : " + triple(wd["part_basse"], " % de la part"), t["largeur"], n)
            if dv and dv["kind"] == "defaut":
                self.assertTrue(t["diversite"].startswith("Défaut"), n)
            if dv and dv["kind"] in ("tournois", "personnes"):
                word = {"tournois": "Tournois effectifs", "personnes": "Personnes effectives"}[dv["kind"]]
                self.assertEqual(t["diversite"], f"{word} {triple(dv)}", n)
        rule = next(x for x in self.fx["regles_generales"] if x.startswith("Diversité par défaut"))
        self.assertIn("au moins 5 pour F, 10 pour M, 20 pour B", rule)            # valeurs de « Défaut »
        self.assertIn("aucune personne au-delà de 25 % des observations (C4)", rule)
        self.assertEqual(G.number("0,60"), Fraction(3, 5))

    def test_seuils_generaux_et_leur_phrase(self):
        gen = self.g.data["general"]
        self.assertEqual((gen["concentration_max"], gen["sans_pseudonyme_max"], gen["periode_inconnue_max"]),
                         ("1/4", "1/10", "1/10"))
        self.assertEqual((REL.CONCENTRATION_MAX, REL.ANONYMOUS_MAX), (Fraction(1, 4), Fraction(1, 10)))
        self.assertIn("Au-delà de 10 % de participations sans pseudonyme stable dans le périmètre",
                      self.fx["population_pseudonymes"])
        self.assertIn("aucun indicateur ne dépasse « faible »", self.fx["format_protocole"])
        self.assertIn("G_T^eff < 5, G_P^eff < 5", self.fx["intervalle_refus"])
        self.assertTrue(any(x == "Source unique : au plus M." for x in self.fx["regles_generales"]))

    def test_conditions_tirees_du_texte(self):
        codes = set()
        for n, r in self.g.rows.items():
            for c in r["conditions"]:
                self.assertNotIn(c["code"], codes)
                codes.add(c["code"])
                src = r["texte"]["refus_si"] if c["effet"] == "refus" else r["texte"]["remarques"]
                self.assertIn(c["texte"], src, c["code"])
        effects = {c["code"]: c["effet"] for r in self.g.rows.values() for c in r["conditions"] if c["effet"] != "refus"}
        self.assertEqual(effects, {"L04.remarque": "anecdotique", "L07.remarque": "plafond_F",
                                   "L08.remarque": "plafond_F", "L13.remarque": "plafond_F",
                                   "L20.remarque": "exploratoire"})
        self.assertEqual({n for n, r in self.g.rows.items() if r["refusal_ref"]}, {11, 21})
        self.assertEqual([c["code"] for c in self.g.conditions(self.g.rows[11])], ["L01.refus.1", "L01.refus.2"])

    def test_statuts_methodes_et_regle_des_25_pour_cent(self):
        st = {n: r["status"] for n, r in self.g.rows.items()}
        self.assertEqual({n for n, s in st.items() if s == "exploratoire"}, {6, 10, 19, 21, 22})
        self.assertEqual({n for n, s in st.items() if s == "controle"}, {17})
        self.assertEqual({n for n, r in self.g.rows.items() if r["method_required"]}, {12, 18})
        self.assertEqual({n for n, r in self.g.rows.items() if r["concentration_25"]},
                         set(range(1, 6)) | {7, 8, 9} | set(range(11, 18)) | {18, 20})          # A4


# ===================================================== B5 : moteur ====
class Base(TmpMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        run_import(self.store, self.index, doc(), now="2026-12-09")
        self.prep = prepare(self.store, "test", index=self.index)
        self.eids = sorted(self.prep["entries"])
        self.esid = self.prep["entries"][self.eids[0]]["scope"]
        self.msid = next(iter(self.prep["matches"].values()))["scope"]

    def sample(self, **over):
        s = S.build(self.prep, unit="participations", observations=self.eids)
        s.update({"G_T_eff": "20", "G_P_eff": "20", "part_premiere_personne": "1/4"})
        s.update(over)
        return s

    def draft(self, iid="meta.share[demo]", answers=None, **over):
        d = {"id": iid, "name": "Indicateur fictif", "estimand": "quantité fictive du périmètre", "nature": "observe",
             "method": {"code": "demo", "description": "méthode fictive"}, "scope_ids": [self.esid],
             "sample": self.sample(), "counts": {"effectif": 2, "sur": 3}, "value": "2/3", "effectif_minimum": 200,
             "answers": answers if answers is not None else
             {"L07.refus.1": False, "L07.refus.2": False, "L07.remarque": False}}
        d.update(over)
        return d

    def ev(self, **kw):
        r = REL.evaluate(self.draft(**kw), self.prep)
        self.assertEqual(validate(r["indicator"])[0], [])
        return r

    def assertRefus(self, r, code):
        ind = r["indicator"]
        self.assertEqual((ind["status"], ind["value"], ind["reliability"], ind["refusal"]["code"]),
                         ("refus", None, None, code))
        self.assertEqual(r["destination"], "expert")


class RefusTests(Base):
    def test_melange_de_perimetres(self):
        self.assertRefus(self.ev(scope_ids=[self.esid, self.msid]), "melange_phases")

    def test_periode_inconnue(self):
        tourn(self.store, self.index, "Coupe Ancienne", "2019-12-01", players(3, "Ancien"))
        self.prep = prepare(self.store, "test", index=self.index)
        r = self.ev()
        self.assertRefus(r, "periode_inconnue")
        self.assertIn("entries 3 sur 6", r["indicator"]["refusal"]["message"])

    def test_non_classe_presente_comme_archetype(self):
        self.assertRefus(self.ev(archetypes=[archetype_key({})]), "non_classe_comme_archetype")

    def test_identifiant_inconnu_et_sans_ligne(self):
        self.assertRefus(self.ev(iid="meta.inconnu"), "identifiant_inconnu")
        for iid in ("deck.core[A]", "evo.emergence[p1]", "meta.tournaments", "arch.stability"):
            self.assertRefus(self.ev(iid=iid, answers={}), "sans_ligne_de_grille")

    def test_condition_de_ligne_remplie_ou_sans_reponse(self):
        r = self.ev(answers={"L07.refus.1": True, "L07.refus.2": False, "L07.remarque": False})
        self.assertRefus(r, "condition_de_ligne")
        self.assertEqual(r["indicator"]["refusal"]["condition"], "L07.refus.1")
        self.assertIn("Plus de 35 % de non classés", r["indicator"]["refusal"]["message"])
        r = self.ev(answers={"L07.refus.1": False, "L07.refus.2": False})              # remarque sans réponse
        self.assertRefus(r, "condition_non_evaluee")
        self.assertEqual(r["indicator"]["refusal"]["condition"], "L07.remarque")
        r = self.ev(iid="perf.variant_wr[A][v]", answers={}, value="1")                # renvoi vers la ligne 1
        self.assertEqual(r["indicator"]["refusal"]["condition"], "L01.refus.1")
        self.assertRefus(self.ev(effectif_minimum=None), "condition_non_evaluee")

    def test_methode_non_disponible(self):                                              # A8
        for iid, ans in (("perf.compare[A][B]", {"L12.refus.1": False}),
                         ("evo.delta[A][p1→p2]", {"L18.refus.1": False, "L18.refus.2": False})):
            r = self.ev(iid=iid, answers=ans, components=["faible", "faible"])
            self.assertRefus(r, "methode_non_disponible")
            self.assertIn("Benjamini–Yekutieli", r["indicator"]["refusal"]["message"])

    def test_priorite_de_la_ligne_sur_l_anecdotique(self):                              # P1
        r = self.ev(iid="perf.wr[A]", answers={}, sample=self.sample(G_T_eff="2"), effectif_minimum=3)
        self.assertRefus(r, "condition_de_ligne")                                       # jamais anecdotique
        r = self.ev(iid="perf.wr[A]", answers={}, effectif_minimum=3)
        self.assertEqual(r["indicator"]["reliability"]["level"], "anecdotique")

    def test_ordre_des_refus(self):
        # mélange avant identifiant sans ligne ; sans ligne avant conditions ; conditions avant méthode
        self.assertRefus(self.ev(iid="deck.core[A]", scope_ids=[self.esid, self.msid]), "melange_phases")
        self.assertRefus(self.ev(iid="deck.core[A]", answers={}), "sans_ligne_de_grille")
        self.assertRefus(self.ev(iid="perf.compare[A][B]", answers={"L12.refus.1": True}), "condition_de_ligne")


class ExploratoireEtAnecdotiqueTests(Base):
    def test_lignes_exploratoires(self):
        cases = (("matchup.estimated[A][B]", {f"L06.refus.{k}": False for k in (1, 2, 3, 4)}),
                 ("perf.top_cut[A]", {}), ("evo.slope[A]", {}),
                 ("matchup.ev_modeled[A]", {"L20.refus.1": False, "L20.refus.2": False}),
                 ("perf.card_association[A][c]", {"L22.refus.1": False}))
        for iid, ans in cases:
            r = self.ev(iid=iid, answers=ans)
            ind = r["indicator"]
            self.assertEqual((ind["status"], ind["reliability"], r["destination"]), ("exploratoire", None, "expert"), iid)

    def test_remarque_exploratoire_remplie(self):
        ans = {"L20.refus.1": False, "L20.refus.2": False, "L20.remarque": True}       # 0,10 < u ≤ 0,30
        r = self.ev(iid="matchup.ev_observed[A]", answers=ans, components=["faible"])
        self.assertEqual(r["indicator"]["status"], "exploratoire")

    def test_anecdotique_sous_le_minimum_de_F(self):                                  # A1, A3, P2
        r = self.ev(effectif_minimum=49)
        ind = r["indicator"]
        self.assertEqual((ind["status"], ind["reliability"]["level"], r["destination"]),
                         ("publiable", "anecdotique", "expert"))
        self.assertEqual(ind["value"], {"effectif": 2, "sur": 3})                     # effectifs seuls
        self.assertEqual(REL.public_problems(ind, "test"),
                         ["seuls les publiables de niveau faible à bonne vont dans le fichier publiable"])

    def test_anecdotique_sous_la_diversite_de_F(self):
        for g in ("49/10", "0"):
            r = self.ev(sample=self.sample(G_T_eff=g))
            self.assertEqual(r["indicator"]["reliability"]["level"], "anecdotique", g)
        r = self.ev(sample=self.sample(G_T_eff="5"))
        self.assertEqual(r["indicator"]["reliability"]["level"], "faible")

    def test_remarque_anecdotique_du_taux_d_egalite(self):
        ans = {"L04.refus.1": False, "L04.remarque": True}                               # moins de 5 nuls
        r = self.ev(iid="perf.draw_rate[A]", answers=ans, effectif_minimum=120)
        self.assertEqual(r["indicator"]["reliability"]["level"], "anecdotique")


class NiveauxEtPlafondsTests(Base):
    def criteria(self, r):
        return {c["criterion"]: c["level"] for c in r["indicator"]["reliability"]["criteria"]}

    def test_minimums_a_leurs_bornes(self):
        for eff, lvl in ((50, "faible"), (99, "faible"), (100, "moyenne"), (199, "moyenne"), (200, "bonne")):
            r = self.ev(effectif_minimum=eff)
            self.assertEqual(self.criteria(r)["minimums"], lvl, eff)
            self.assertEqual(r["indicator"]["reliability"]["level"], "faible")         # plafond du protocole

    def test_diversite_a_ses_bornes(self):
        for g, lvl in (("5", "faible"), ("199/20", "faible"), ("10", "moyenne"), ("20", "bonne")):
            r = self.ev(sample=self.sample(G_T_eff=g))
            self.assertEqual(self.criteria(r)["diversite"], lvl, g)
        r = self.ev(iid="matchup.observed[A][B]", answers={}, effectif_minimum=80,
                    sample=self.sample(G_T_eff="20", G_P_eff="9", G_P_eff_par_role={"pilotes_A": "9", "pilotes_B": "12"}))                    # défaut : G_T et G_P
        self.assertEqual(self.criteria(r)["diversite"], "faible")

    def test_jamais_au_dessus_de_faible_sans_protocole(self):
        r = self.ev()
        rel = r["indicator"]["reliability"]
        self.assertEqual(set(rel), {"level", "criteria"})
        largeur = next(c for c in rel["criteria"] if c["criterion"] == "largeur")
        self.assertEqual((rel["level"], largeur["level"], largeur["determinant"], largeur["statut_couverture"]),
                         ("faible", "faible", True, "non_demontree"))
        self.assertIn("Couverture non démontrée", r["indicator"]["method"]["mentions"])
        self.assertEqual([c["criterion"] for c in rel["criteria"] if "statut_couverture" in c], ["largeur"])
        self.assertEqual(r["destination"], "public")
        self.assertEqual(REL.public_problems(r["indicator"], "test"), [])
        self.assertEqual(REL.public_problems(r["indicator"], "real"),
                         ["jeu de l'indicateur (test) différent de celui du fichier (real)"])
        self.assertTrue(REL.public_problems(r["indicator"], "reference"))

    def test_source_unique(self):
        r = self.ev()
        self.assertEqual(self.criteria(r)["source_unique"], "moyenne")
        self.assertIn("Source unique", r["indicator"]["method"]["mentions"])

    def test_sans_pseudonyme(self):
        r = self.ev(sample=self.sample(sans_pseudonyme=1, part_sans_pseudonyme="1/10"))
        self.assertNotIn("sans_pseudonyme", self.criteria(r))                          # 10 % exactement : admis
        self.assertTrue(any("sans pseudonyme" in m for m in r["indicator"]["method"]["mentions"]))
        r = self.ev(sample=self.sample(sans_pseudonyme=1, part_sans_pseudonyme="1/9"))
        self.assertEqual(self.criteria(r)["sans_pseudonyme"], "faible")
        self.assertTrue(any("dépendance par personne jugée incomplète" in m for m in r["indicator"]["method"]["mentions"]))
        r = self.ev(sample=self.sample(sans_pseudonyme=None, part_sans_pseudonyme=None, participations_perimetre=None))
        self.assertRefus(r, "condition_non_calculable")                                # jamais tenu pour respecté
        self.assertEqual(r["indicator"]["refusal"]["condition"], "sans_pseudonyme")

    def test_concentration(self):
        r = self.ev(sample=self.sample(part_premiere_personne="1/4"))
        self.assertNotIn("concentration", self.criteria(r))                            # 25 % exactement
        r = self.ev(sample=self.sample(part_premiere_personne="26/100"))
        self.assertEqual(self.criteria(r)["concentration"], "faible")

    def test_remarque_au_plus_F(self):
        r = self.ev(answers={"L07.refus.1": False, "L07.refus.2": False, "L07.remarque": True})
        self.assertEqual(self.criteria(r)["remarque"], "faible")

    def test_ligne_20_jamais_classee_automatiquement(self):
        """« Toutes les cases utilisées au moins F » / « Celle des cases » : interprétation en attente."""
        ans = {"L20.refus.1": False, "L20.refus.2": False, "L20.remarque": False}
        for comps in (["moyenne", "faible"], ["bonne", "bonne"], ["faible", "anecdotique"], None):
            r = self.ev(iid="matchup.ev_observed[A]", answers=ans, components=comps)
            self.assertRefus(r, "regle_non_validee")
            self.assertIn("Toutes les cases utilisées au moins F", r["indicator"]["refusal"]["message"])
        ans["L20.refus.1"] = True                                                         # u > 0,30 : refus de ligne d'abord
        self.assertRefus(self.ev(iid="matchup.ev_observed[A]", answers=ans), "condition_de_ligne")
        self.assertEqual({n for n, r in G.load().rows.items() if r.get("interpretation_en_attente")}, {20})

    def test_traces_et_entrees(self):
        r = self.ev()
        inp = r["indicator"]["inputs"]
        self.assertEqual(set(inp), {"moteur", "grille_sha256", "registre_sha256"})
        self.assertEqual(inp["grille_sha256"], G.load().sha256)
        self.assertRegex(inp["moteur"]["code_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(r["indicator"]["excluded"], self.prep["excluded"]["core"])

    def test_projets_mal_formes_et_mot_interdit(self):
        for over in ({"nature": "observé"}, {"scope_ids": []}, {"counts": {"x": 1}}, {"answers": {"a": "oui"}},
                     {"scope_ids": ["inexistant"]}, {"components": ["parfaite"]}):
            with self.assertRaises(REL.DraftError, msg=over):
                REL.evaluate(self.draft(**over), self.prep)
        with self.assertRaises(REL.IndicatorInvalid):
            REL.evaluate(self.draft(name="Résultat garanti"), self.prep)


# ======================= conditions « Refus si » : toutes évaluées avant classement ====
ENGINE_EXPECTED = {"L01.refus.1": ("valeur_0_ou_1", None), "L01.refus.2": ("grappes_effectives_lt", 5),
                   "L02.refus.1": ("effectif_lt", 15), "L05.refus.1": ("personnes_par_cote_lt", 5),
                   "L08.refus.1": ("effectif_lt", 5), "L13.refus.2": ("effectif_lt", 5),
                   "L15.refus.1": ("effectif_lt", 10), "L19.refus.1": ("effectif_lt", 4)}
ROW_IDS = {1: "perf.wr[A]", 2: "perf.pilot_level[A]", 3: "perf.gwr[A]", 4: "perf.draw_rate[A]",
           5: "matchup.observed[A][B]", 6: "matchup.estimated[A][B]", 7: "meta.share[A]", 8: "perf.top_conversion[A]",
           9: "perf.percentile[A]", 11: "perf.variant_wr[A][v]", 12: "perf.compare[A][B]", 13: "deck.inclusion[A][c]",
           14: "deck.lift[A][c]", 15: "deck.consensus[A]", 16: "meta.diversity", 18: "evo.delta[A][p1→p2]",
           19: "evo.slope[A]", 20: "matchup.ev_observed[A]", 21: "matchup.ev_modeled[A]",
           22: "perf.card_association[A][c]"}


class ConditionsTests(Base):
    """Chaque condition est réellement évaluée ; vraie → refus ; non calculable → blocage ; jamais
    d'anecdotique (ni de classement) si une condition n'est pas évaluée."""

    def setUp(self):
        super().setUp()
        self.g = G.load()

    def two_sides(self, a="12", b="12"):
        return self.sample(G_P_eff_par_role={"pilotes_A": a, "pilotes_B": b})

    def module_answers(self, n, value=False, skip=None):
        return {c["code"]: value for c in self.g.conditions(self.g.rows[n])
                if c["evaluation"]["kind"] == "module" and c["code"] != skip}

    def safe(self, n, **over):
        """Projet où toutes les conditions de la ligne sont évaluées fausses ; effectif au seuil de la
        condition d'effectif s'il y en a une (égal n'est pas « moins de »), sinon sous F."""
        seuils = [c["evaluation"]["seuil"] for c in self.g.conditions(self.g.rows[n])
                  if c["evaluation"]["kind"] == "effectif_lt"]
        kw = dict(iid=ROW_IDS[n], answers=self.module_answers(n), effectif_minimum=seuils[0] if seuils else Fraction(1, 2),
                  sample=self.two_sides(), components=["anecdotique"], value="1/2")
        kw.update(over)
        return kw

    def test_repartition_moteur_et_module(self):
        got = {c["code"]: (c["evaluation"]["kind"], c["evaluation"].get("seuil"))
               for r in self.g.rows.values() for c in r["conditions"] if c["evaluation"]["kind"] != "module"}
        self.assertEqual(got, ENGINE_EXPECTED)
        for r in self.g.rows.values():                                  # le seuil est celui de la phrase
            for c in r["conditions"]:
                sl = c["evaluation"].get("seuil")
                if sl is not None:
                    self.assertIn(str(sl), c["texte"], c["code"])
        self.assertEqual(set(ROW_IDS), {n for n, r in self.g.rows.items() if self.g.conditions(r)} - {17})

    def test_chaque_condition_est_evaluee(self):
        """Pour chaque condition de chaque ligne : la rendre vraie refuse sur CETTE condition."""
        checked = set()
        for n, iid in ROW_IDS.items():
            row = self.g.rows[n]
            for c in self.g.conditions(row):
                if c["effet"] != "refus":
                    continue
                kind = c["evaluation"]["kind"]
                kw = self.safe(n)
                if kind == "module":
                    kw["answers"] = dict(kw["answers"], **{c["code"]: True})
                elif kind == "valeur_0_ou_1":
                    kw["value"] = "0"
                elif kind == "grappes_effectives_lt":
                    kw["sample"] = dict(self.two_sides(), G_P_eff="49/10")
                elif kind == "personnes_par_cote_lt":
                    kw["sample"] = self.two_sides("12", "49/10")
                elif kind == "effectif_lt":
                    kw["effectif_minimum"] = c["evaluation"]["seuil"] - 1
                r = self.ev(**kw)
                self.assertRefus(r, "condition_de_ligne")
                self.assertEqual(r["indicator"]["refusal"]["condition"], c["code"], (n, c["code"]))
                checked.add(c["code"])
        expected = {c["code"] for r in self.g.rows.values() for c in r["conditions"] if c["effet"] == "refus"}
        self.assertEqual(checked, expected - {"L17.refus.1"})               # ligne 17 : contrôle, sans identifiant

    def test_conditions_moteur_aux_bornes(self):
        self.assertRefus(self.ev(**self.safe(1, value="1")), "condition_de_ligne")
        for v in ("1/2", "999/1000", "1/1000"):
            self.assertNotEqual(self.ev(**self.safe(1, value=v))["indicator"]["status"], "refus", v)
        r = self.ev(**self.safe(1, sample=dict(self.two_sides(), G_T_eff="5", G_P_eff="5")))
        self.assertNotEqual(r["indicator"]["status"], "refus")              # 5 n'est pas < 5
        r = self.ev(**self.safe(5, sample=self.two_sides("5", "5")))
        self.assertNotEqual(r["indicator"]["status"], "refus")
        for n, seuil in ((2, 15), (8, 5), (13, 5), (15, 10), (19, 4)):
            kw = self.safe(n, effectif_minimum=seuil)
            st = self.ev(**kw)["indicator"]
            self.assertNotEqual(st.get("refusal", {}).get("code"), "condition_de_ligne", n)
            r = self.ev(**self.safe(n, effectif_minimum=Fraction(seuil * 10 - 1, 10)))
            self.assertRefus(r, "condition_de_ligne")

    def test_condition_non_calculable_bloque(self):
        cases = [(1, {"value": None}), (1, {"value": "abc"}), (1, {"value": "3/2"}),
                 (1, {"sample": dict(self.two_sides(), G_T_eff=None)}),
                 (5, {"sample": self.sample()}),                                  # un seul côté connu
                 (5, {"sample": self.sample(G_P_eff_par_role={"a": "9", "b": None})}),
                 (2, {"effectif_minimum": None}), (19, {"effectif_minimum": None})]
        for n, over in cases:
            r = self.ev(**self.safe(n, **over))
            self.assertRefus(r, "condition_non_calculable")
            self.assertIn("(le moteur)", r["indicator"]["refusal"]["message"], (n, over))
        for n in (3, 7, 13, 20):                                                  # le module dit « non calculable »
            c = next(c for c in self.g.conditions(self.g.rows[n]) if c["evaluation"]["kind"] == "module")
            kw = self.safe(n)
            kw["answers"] = dict(kw["answers"], **{c["code"]: None})
            r = self.ev(**kw)
            self.assertRefus(r, "condition_non_calculable")
            self.assertEqual(r["indicator"]["refusal"]["condition"], c["code"])

    def test_jamais_anecdotique_sans_evaluation(self):
        """Effectif sous F partout : sans la réponse d'une condition, refus — jamais anecdotique."""
        for n in ROW_IDS:
            for c in self.g.conditions(self.g.rows[n]):
                if c["evaluation"]["kind"] != "module":
                    continue
                r = self.ev(**self.safe(n, answers=self.module_answers(n, skip=c["code"])))
                self.assertRefus(r, "condition_non_evaluee")
                self.assertEqual(r["indicator"]["refusal"]["condition"], c["code"])
        r = self.ev(**self.safe(1))
        self.assertEqual(r["indicator"]["reliability"]["level"], "anecdotique")   # toutes évaluées : classé

    def test_le_module_ne_repond_pas_a_la_place_du_moteur(self):
        for n, code in ((1, "L01.refus.1"), (5, "L05.refus.1"), (19, "L19.refus.1")):
            kw = self.safe(n)
            kw["answers"] = dict(kw["answers"], **{code: False})
            with self.assertRaises(REL.DraftError):
                REL.evaluate(self.draft(**kw), self.prep)
        kw = self.safe(7)
        kw["answers"] = dict(kw["answers"], L99="x")
        with self.assertRaises(REL.DraftError):
            REL.evaluate(self.draft(**dict(kw, answers=dict(kw["answers"], L99=False))), self.prep)


# ============================ données non réelles : jamais publiées comme réelles ====
class DonneesNonReellesTests(Base):
    def test_jamais_publie_comme_reel(self):
        """Dépendance du palier C (écriture de meta-stats.json) : le contrôle existe déjà."""
        ind = self.ev()["indicator"]
        self.assertEqual(ind["scope"]["dataset"], "test")
        self.assertEqual(REL.public_problems(ind, "test"), [])
        for ds in ("test", "simulation", "reference"):
            forged = dict(ind, scope=dict(ind["scope"], dataset=ds))
            self.assertTrue(REL.public_problems(forged, "real"), ds)
        self.assertTrue(REL.public_problems(dict(ind, scope=None), "real"))             # jeu inconnu
        self.assertTrue(REL.public_problems(dict(ind, scope=dict(ind["scope"], dataset="reference")), "reference"))


if __name__ == "__main__":
    unittest.main()
