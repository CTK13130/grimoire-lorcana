"""Étape 1, palier B : format d'indicateur et de refus (B1), échantillon et effectifs efficaces (B2).
Dossiers temporaires « test » ; aucune donnée réelle."""
import copy
import json
import os
import tempfile
import unittest
from fractions import Fraction

from meta.engine.importer import run_import
from meta.engine.stats import indicator as I
from meta.engine.stats import sample as S
from meta.engine.stats.reliability import evaluate
from meta.engine.stats.scope import prepare
from meta.engine.tests.helpers import DECK_FR, TmpMixin, doc


def players(n, prefix, deck=None):
    return [dict({"player": f"{prefix} {i:03d}", "rank": i}, **({"deck": deck} if deck else {}))
            for i in range(1, n + 1)]


def tourn(store, index, name, date, entries, matches=(), anonymous=False, fmt="core"):
    t = {"name": name, "date": date, "format": fmt, "organizer": f"Org {name}", "players": None,
         "structure": {"rounds": 6, "best_of": 3, "top_cut": 0}}
    rep = run_import(store, index, doc(collected_at="2026-12-09", tournament=t, entries=list(entries),
                                       matches=list(matches)), anonymous=anonymous, now="2026-12-09")
    assert rep["status"] == "imported", rep
    return rep


SHARE_ANSWERS = {"L07.refus.1": False, "L07.refus.2": False, "L07.remarque": False}


class Base(TmpMixin, unittest.TestCase):
    def prep_simple(self):
        run_import(self.store, self.index, doc(), now="2026-12-09")
        return prepare(self.store, "test", index=self.index)

    def draft(self, prep, **over):
        eids = sorted(prep["entries"])
        d = {"id": "meta.share[demo]", "name": "Part fictive", "estimand": "part des participations du périmètre",
             "nature": "observe", "method": {"code": "part.logit", "description": "part observée"},
             "scope_ids": [prep["entries"][eids[0]]["scope"]],
             "sample": S.build(prep, unit="participations", observations=eids),
             "counts": {"effectif": 1, "sur": len(eids)}, "value": f"1/{len(eids)}", "effectif_minimum": 50,
             "answers": dict(SHARE_ANSWERS)}
        d.update(over)
        return d

    def valid_indicator(self):
        prep = self.prep_simple()
        d = self.draft(prep)
        d["sample"] = dict(d["sample"], G_T_eff="5", G_P_eff="5")
        r = evaluate(d, prep)
        self.assertEqual(r["indicator"]["reliability"]["level"], "faible")
        return r["indicator"]


# ================================================================ B1 : format ====
class FormatTests(Base):
    def test_indicateur_valide_et_champs_du_cahier(self):
        ind = self.valid_indicator()
        self.assertEqual(I.validate(ind), ([], []))
        self.assertEqual(list(ind), list(I.FIELDS))                      # ordre du cahier
        self.assertIsNone(ind["interval"])
        rel = ind["reliability"]
        self.assertEqual(set(rel), {"level", "criteria"})                 # « avec les critères qui ont fixé le niveau »
        largeur = next(c for c in rel["criteria"] if c["criterion"] == "largeur")
        self.assertEqual((largeur["statut_couverture"], largeur["determinant"]), ("non_demontree", True))
        self.assertIn("Couverture non démontrée", ind["method"]["mentions"])

    def test_champ_manquant_ou_inconnu(self):
        ind = self.valid_indicator()
        for k in I.FIELDS:
            bad = {x: v for x, v in ind.items() if x != k}
            self.assertTrue(I.validate(bad)[0], k)
        self.assertTrue(I.validate(dict(ind, couleur="bleu"))[0])

    def test_vocabulaires_fermes(self):
        ind = self.valid_indicator()
        for k, v in (("status", "publié"), ("nature", "observé"), ("module", 5), ("id", "Meta.share"),
                     ("id", "meta.share[a][b"), ("sources", ["source avec espace"])):
            self.assertTrue(I.validate(dict(ind, **{k: v}))[0], (k, v))
        rel = dict(ind["reliability"], level="refus")                    # A2 : jamais un niveau
        self.assertTrue(I.validate(dict(ind, reliability=rel))[0])
        for extra in ({"coverage": "non_demontree"}, {"determining": "largeur"}):          # ancienne structure
            self.assertTrue(I.validate(dict(ind, reliability=dict(ind["reliability"], **extra)))[0], extra)
        crit = [dict(c, statut_couverture="garantie") if c["criterion"] == "largeur" else c
                for c in ind["reliability"]["criteria"]]
        self.assertTrue(I.validate(dict(ind, reliability=dict(ind["reliability"], criteria=crit)))[0])
        crit = [dict(c, determinant=False) for c in ind["reliability"]["criteria"]]          # aucun critère déterminant
        self.assertTrue(I.validate(dict(ind, reliability=dict(ind["reliability"], criteria=crit)))[0])

    def test_refus(self):
        ind = self.valid_indicator()
        ref = dict(ind, status="refus", value=None, reliability=None,
                   refusal={"code": "sans_ligne_de_grille", "message": "sans ligne", "missing": None})
        self.assertEqual(I.validate(ref)[0], [])
        for bad in (dict(ref, value="1/3"), dict(ref, reliability=ind["reliability"]),
                    dict(ref, refusal={"code": "motif_invente", "message": "x", "missing": None}),
                    dict(ref, refusal={"code": "sans_ligne_de_grille", "message": " ", "missing": None}),
                    {k: v for k, v in ref.items() if k != "refusal"}):
            self.assertTrue(I.validate(bad)[0], bad.get("refusal"))
        self.assertTrue(I.validate(dict(ind, refusal=ref["refusal"]))[0])      # pas de motif hors refus

    def test_anecdotique_en_effectifs_seuls(self):
        ind = self.valid_indicator()
        rel = {"level": "anecdotique", "criteria": [{"criterion": "minimums", "level": "anecdotique",
                                                     "label": "Effectif sous F", "determinant": True}]}
        ok = dict(ind, reliability=rel, value={"effectif": 1, "sur": 3})
        self.assertEqual(I.validate(ok)[0], [])
        for v in ("1/3", 0.33, {"effectif": 1}, {"effectif": 1, "sur": 3, "part": "1/3"}, None):
            self.assertTrue(I.validate(dict(ok, value=v))[0], v)

    def test_exploratoire_sans_niveau(self):
        ind = self.valid_indicator()
        ok = dict(ind, status="exploratoire", reliability=None)
        self.assertEqual(I.validate(ok)[0], [])
        self.assertTrue(I.validate(dict(ok, reliability=ind["reliability"]))[0])

    def test_aucun_intervalle_ni_borne_a_l_etape_1(self):
        ind = self.valid_indicator()
        p, _ = I.validate(dict(ind, interval={"low": "1/4", "high": "1/2"}))
        self.assertTrue(any("sans statut de couverture" in x for x in p))
        p, _ = I.validate(dict(ind, interval={"low": "1/4", "high": "1/2", "coverage": "non_demontree"}))
        self.assertTrue(any("étape 1" in x for x in p))
        self.assertTrue(I.validate(dict(ind, bounds={"low": "0", "high": "1"}))[0])

    def test_mot_garanti_dans_les_textes_destines_a_l_utilisateur(self):
        ind = self.valid_indicator()
        crit = copy.deepcopy(ind["reliability"])
        for word in ("garanti", "garantie", "garantis", "garanties", "GARANTIE", "Garantis"):
            for build in (lambda w: dict(ind, name=f"Taux {w}"),
                          lambda w: dict(ind, estimand=f"part {w}"),
                          lambda w: dict(ind, method=dict(ind["method"], description=f"méthode {w}")),
                          lambda w: dict(ind, method=dict(ind["method"], mentions=[f"résultat {w}."])),
                          lambda w: dict(ind, reliability=dict(crit, criteria=[dict(crit["criteria"][0],
                                                                                    label=f"({w})")]
                                                               + crit["criteria"][1:]))):
                p, _ = I.validate(build(word))
                self.assertTrue(any("mot interdit" in x for x in p), word)
        ref = dict(ind, status="refus", value=None, reliability=None,
                   refusal={"code": "sans_ligne_de_grille", "message": "Résultat non garanti", "missing": None})
        self.assertTrue(any("refusal.message" in x for x in I.validate(ref)[0]))
        for word in ("garantir", "garantissent", "garantit", "garantirons"):            # autres mots : libres
            self.assertEqual(I.validate(dict(ind, name=f"Ne pas {word}"))[0], [], word)

    def test_champs_techniques_jamais_bloques_par_la_recherche_de_mots(self):
        ind = self.valid_indicator()
        ok = dict(ind, method=dict(ind["method"], code="garanti_x"),
                  inputs=dict(ind["inputs"], note_technique="garanti"),
                  sources=["boutique-garantie", "ctk-manual"])
        p, w = I.validate(ok)
        self.assertEqual(p, [])                                                    # P3 : pas de blocage
        self.assertEqual(len(w), 1)
        self.assertIn("boutique-garantie", w[0])                                   # mais signalé

    def test_aucune_cle_de_personne(self):
        ind = self.valid_indicator()
        for leak in ("p_0123456789abcdef", "sans_pseudonyme:e_123"):
            p, _ = I.validate(dict(ind, method=dict(ind["method"], mentions=[f"voir {leak}"])))
            self.assertTrue(any("clé de personne" in x for x in p), leak)
            p, _ = I.validate(dict(ind, inputs=dict(ind["inputs"], x=leak)))
            self.assertTrue(p, leak)

    def test_echantillon_bien_forme(self):
        ind = self.valid_indicator()
        for k, v in (("G_T_eff", "0.5"), ("G_T_eff", 5), ("part_premiere_personne", "1/0"), ("listes", -1),
                     ("unite", "joueurs")):
            self.assertTrue(I.validate(dict(ind, sample=dict(ind["sample"], **{k: v})))[0], (k, v))
        self.assertTrue(I.validate(dict(ind, sample={k: v for k, v in ind["sample"].items() if k != "listes"}))[0])


# ============================================================ B2 : échantillon ====
class EffectifsEfficacesTests(unittest.TestCase):
    """Formule du cahier : G^eff = (Σ m_g)² / Σ m_g², en fractions exactes."""

    def test_cas_de_controle_valides(self):
        # un seul pilote de A, 10 matchs contre 10 adversaires différents
        self.assertEqual(S.g_eff([10]), 1)                                   # pilotes
        self.assertEqual(S.g_eff([1] * 10), 10)                              # adversaires
        self.assertEqual(S.g_eff([10] + [1] * 10), Fraction(40, 11))          # rôles confondus : écarté
        self.assertEqual(S.g_eff([4] * 5), 5)                                 # 5 tournois de 4 matchs
        self.assertEqual(S.g_eff([8, 1, 1, 1, 1]), Fraction(144, 68))          # environ 2,1
        self.assertEqual(S.top_share([1, 1, 1, 1]), Fraction(1, 4))           # 25 % exactement

    def test_bornes_exactes(self):
        self.assertTrue(S.g_eff([1] * 5) >= 5)
        self.assertFalse(S.g_eff([2, 1, 1, 1, 1]) >= 5)                        # 36/8 = 4,5
        self.assertFalse(S.top_share([2, 1, 1, 1, 1, 1, 1]) > Fraction(1, 4))  # 2/8 = 25 %
        self.assertTrue(S.top_share([3, 1, 1, 1, 1, 1, 1]) > Fraction(1, 4))   # 3/9
        self.assertIsNone(S.g_eff([]))
        self.assertIsNone(S.top_share([]))

    def test_ecriture_exacte(self):
        self.assertEqual(S.fstr(Fraction(144, 68)), "36/17")
        self.assertEqual(S.fstr(Fraction(5)), "5")
        self.assertIsNone(S.fstr(None))
        self.assertEqual(S.parse("36/17"), Fraction(36, 17))


class EchantillonTests(TmpMixin, unittest.TestCase):
    def test_echantillon_de_participations(self):
        run_import(self.store, self.index, doc(), now="2026-12-09")
        prep = prepare(self.store, "test", index=self.index)
        s = S.build(prep, unit="participations", observations=sorted(prep["entries"]))
        self.assertEqual((s["participations"], s["listes"], s["tournois"], s["personnes_distinctes"]), (3, 2, 1, 3))
        self.assertEqual((s["G_T_eff"], s["G_P_eff"], s["part_premiere_personne"]), ("1", "3", "1/3"))
        self.assertEqual((s["sans_pseudonyme"], s["part_sans_pseudonyme"]), (0, "0"))
        self.assertIsNone(s["matchs"])
        self.assertEqual(set(s), set(I.SAMPLE_KEYS))

    def test_echantillon_de_matchs_par_role(self):
        run_import(self.store, self.index, doc(), now="2026-12-09")
        prep = prepare(self.store, "test", index=self.index)
        mids = sorted(prep["matches"])
        m = [prep["matches"][x] for x in mids]
        roles = {"pilotes": [x["persons"][0] for x in m], "adversaires": [x["persons"][1] for x in m]}
        s = S.build(prep, unit="matchs", observations=mids, roles=roles)
        self.assertEqual((s["matchs"], s["observations"]), (2, 2))
        self.assertEqual(s["G_P_eff"], min(s["G_P_eff_par_role"].values(), key=Fraction))
        with self.assertRaises(S.SampleError):
            S.build(prep, unit="matchs", observations=mids)                     # rôles obligatoires

    def test_listes_conformes_seulement(self):
        run_import(self.store, self.index, doc(), now="2026-12-09")
        prep = prepare(self.store, "test", index=self.index)
        usable = sorted(k for k, v in prep["entries"].items() if v["deck_usable"])
        s = S.build(prep, unit="listes", observations=usable)
        self.assertEqual(s["listes"], 2)
        with self.assertRaises(S.SampleError):
            S.build(prep, unit="listes", observations=sorted(prep["entries"]))  # une liste incomplète

    def test_erreurs(self):
        run_import(self.store, self.index, doc(), now="2026-12-09")
        prep = prepare(self.store, "test", index=self.index)
        e = sorted(prep["entries"])
        for kw in ({"unit": "joueurs", "observations": e}, {"unit": "participations", "observations": e + e[:1]},
                   {"unit": "participations", "observations": ["e_inconnue"]}):
            with self.assertRaises(S.SampleError):
                S.build(prep, **kw)

    def part_sans_pseudonyme(self, named):
        tourn(self.store, self.index, "Coupe Nommee", "2026-11-02", players(named, "Nom"))
        tourn(self.store, self.index, "Coupe Anonyme", "2026-11-12", [{"rank": 1}], anonymous=True)
        prep = prepare(self.store, "test", index=self.index)
        s = S.build(prep, unit="participations", observations=sorted(prep["entries"]))
        return s, prep

    def test_part_sans_pseudonyme_dix_pour_cent_exactement(self):
        s, _ = self.part_sans_pseudonyme(9)
        self.assertEqual((s["sans_pseudonyme"], s["part_sans_pseudonyme"]), (1, "1/10"))
        self.assertEqual(s["personnes_distinctes"], 10)                     # sans pseudonyme : personne distincte

    def test_part_sans_pseudonyme_au_dela(self):
        s, _ = self.part_sans_pseudonyme(8)
        self.assertEqual(s["part_sans_pseudonyme"], "1/9")

    def test_part_sans_pseudonyme_denominateur_du_perimetre(self):
        """Même dénominateur pour tout indicateur du périmètre : toutes les participations comptées
        (avec ou sans liste), quelle que soit la sous-population observée ; phase ignorée."""
        s, prep = self.part_sans_pseudonyme(9)
        named = sorted(k for k, v in prep["entries"].items() if not v["anonymous"])[:2]
        sub = S.build(prep, unit="participations", observations=named)
        self.assertEqual((sub["participations_perimetre"], sub["sans_pseudonyme"], sub["part_sans_pseudonyme"]),
                         (10, 1, "1/10"))                                   # pas 0/2
        self.assertEqual(s["participations_perimetre"], 10)

    def test_part_sans_pseudonyme_d_un_echantillon_de_matchs(self):
        """Matchs (phase suisse) : même dénominateur, les participations du périmètre, phase ignorée."""
        run_import(self.store, self.index, doc(), now="2026-12-09")
        tourn(self.store, self.index, "Coupe Anonyme", "2026-11-12", [{"rank": 1}], anonymous=True)
        prep = prepare(self.store, "test", index=self.index)
        mids = sorted(prep["matches"])
        m = [prep["matches"][x] for x in mids]
        self.assertTrue(m)
        self.assertNotEqual(m[0]["scope"], next(iter(prep["entries"].values()))["scope"])   # phase différente
        sm = S.build(prep, unit="matchs", observations=mids, roles={"p": [x["persons"][0] for x in m]})
        se = S.build(prep, unit="participations", observations=sorted(prep["entries"]))
        self.assertEqual((sm["participations_perimetre"], sm["sans_pseudonyme"], sm["part_sans_pseudonyme"]),
                         (se["participations_perimetre"], 1, se["part_sans_pseudonyme"]))
        self.assertEqual(sm["part_sans_pseudonyme"], "1/4")

    def test_part_sans_pseudonyme_exclut_les_autres_perimetres(self):
        tourn(self.store, self.index, "Coupe Nommee", "2026-11-02", players(9, "Nom"))
        tourn(self.store, self.index, "Coupe Anonyme", "2026-11-12", [{"rank": 1}], anonymous=True)
        tourn(self.store, self.index, "Coupe Infinie", "2026-11-12", [{"rank": 1}, {"rank": 2}], anonymous=True,
              fmt="infinity")                                               # autre format : autre périmètre
        prep = prepare(self.store, "test", index=self.index)
        core = sorted(k for k, v in prep["entries"].items() if prep["scopes"][v["scope"]]["scope"]["format"] == "core")
        s = S.build(prep, unit="participations", observations=core)
        self.assertEqual((s["participations_perimetre"], s["sans_pseudonyme"], s["part_sans_pseudonyme"]),
                         (10, 1, "1/10"))
        mixed = S.build(prep, unit="participations", observations=sorted(prep["entries"]))
        self.assertIsNone(mixed["part_sans_pseudonyme"])                    # plusieurs périmètres : non calculable

    def test_aucune_cle_de_personne_dans_l_echantillon(self):
        s, prep = self.part_sans_pseudonyme(3)
        txt = json.dumps(s)
        self.assertIsNone(I.PERSON_RE.search(txt))
        for e in prep["entries"].values():
            self.assertNotIn(e["person"], txt)


if __name__ == "__main__":
    unittest.main()
