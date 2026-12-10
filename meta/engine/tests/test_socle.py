"""Étape 1, palier A : clés d'identification (T1.1), périmètres et contrôle avant calcul (T1.2).
Dossiers temporaires « test » uniquement ; meta/db n'est jamais lu ni écrit."""
import copy
import json
import random
import unittest

from meta.engine import identities
from meta.engine.importer import run_import
from meta.engine.integrity import check
from meta.engine.population import population
from meta.engine.review import decide, reject_tournament
from meta.engine.stats import keys as K
from meta.engine.stats.scope import PrepareRefused, mixing, prepare, scope_id
from meta.engine.store import dumps
from meta.engine.tests.helpers import DECK_FR, TmpMixin, doc

BO1 = {"rounds": 6, "best_of": 1, "top_cut": 4}


def players(n, prefix="Joueur"):
    return [{"player": f"{prefix} {i:02d}", "rank": i} for i in range(1, n + 1)]


def state(store):
    return {k: sorted(dumps(r) for r in v.values()) for k, v in store.t.items()}


class Base(TmpMixin, unittest.TestCase):
    def imp(self, now="2026-12-09", **over):
        rep = run_import(self.store, self.index, doc(**over), now=now)
        self.assertEqual(rep["status"], "imported", rep)
        return rep

    def tournament(self, name, date, entries, matches=(), structure=None, fmt="core"):
        t = {"name": name, "date": date, "format": fmt, "organizer": f"Org {name}", "players": None}
        if structure:
            t["structure"] = structure
        return self.imp(collected_at="2026-12-09", tournament=t, entries=list(entries), matches=list(matches))


# ===================================================================== T1.1 clés ====
class ClesTests(Base):
    def test_personne_pseudonymes_lies_puis_revoques(self):
        self.tournament("Coupe Alpha", "2026-11-01", [{"player": "Alice Martin", "rank": 1}])
        self.tournament("Coupe Beta", "2026-11-20", [{"player": "Alice M.", "rank": 1}])
        es = sorted(self.store.all("entries"), key=lambda e: e["tournament_id"])
        a, b = es[0]["player_id"], es[1]["player_id"]
        self.assertNotEqual(a, b)
        pk = K.PersonKeys(self.store)
        self.assertNotEqual(pk.of_entry(es[0]), pk.of_entry(es[1]))            # deux personnes
        link = identities.link(self.store, a, b, by="ctk")
        pk = K.PersonKeys(self.store)
        self.assertEqual(pk.of_entry(es[0])[0], pk.of_entry(es[1])[0])         # une seule personne
        self.assertEqual(pk.of_entry(es[0])[0], min(a, b))
        identities.revoke(self.store, link["id"], by="ctk", reason="erreur")
        pk = K.PersonKeys(self.store)
        self.assertNotEqual(pk.of_entry(es[0])[0], pk.of_entry(es[1])[0])      # révoquée : de nouveau deux

    def test_participation_sans_pseudonyme(self):
        rep = run_import(self.store, self.index, doc(matches=[]), anonymous=True, now="2026-12-09")
        es = [e for e in self.store.all("entries") if e["tournament_id"] == rep["tournament_id"]]
        pk = K.PersonKeys(self.store)
        got = [pk.of_entry(e) for e in es]
        self.assertTrue(all(anon for _, anon in got))
        self.assertEqual(len({k for k, _ in got}), len(es))                      # personnes distinctes
        self.assertTrue(all(k == K.ANONYMOUS_PREFIX + e["id"] for (k, _), e in zip(got, es)))

    def test_cle_de_liste(self):
        self.imp(matches=[])
        e = next(e for e in self.store.all("entries") if e.get("decklist_id"))
        d = self.store.get("decklists", e["decklist_id"])
        self.assertEqual(K.deck_key(self.store, e), {"exact": d["id"], "functional": d["functional_fingerprint"]})
        twin = dict(copy.deepcopy(d), id="d_autre_impression")                 # mêmes cartes au sens ckey
        self.store.put("decklists", twin)
        e2 = dict(e, decklist_id=twin["id"])
        k1, k2 = K.deck_key(self.store, e), K.deck_key(self.store, e2)
        self.assertNotEqual(k1["exact"], k2["exact"])
        self.assertEqual(k1["functional"], k2["functional"])                   # même liste fonctionnelle
        self.assertIsNone(K.deck_key(self.store, dict(e, decklist_id=None)))
        with self.assertRaises(K.KeyError_):
            K.deck_key(self.store, dict(e, decklist_id="d_inconnue"))

    def test_archetype_jamais_classe_a_l_etape_1(self):
        e = {"id": "e_x", "archetype_id": "a_quelque_chose"}
        k = K.archetype_key(e)
        self.assertEqual(k, {"definitions_version": "aucune", "archetype": "non_classe"})
        self.assertFalse(K.is_archetype(k))                                   # « non classé » n'est pas un archétype
        self.assertFalse(K.is_archetype({"definitions_version": "v1", "archetype": "non_classe"}))
        self.assertFalse(K.is_archetype(None))
        with self.assertRaises(K.KeyError_):
            K.archetype_key(e, definitions_version="v1")

    def test_cles_de_tournoi_et_de_match(self):
        rep = self.imp()
        t = self.store.get("tournaments", rep["tournament_id"])
        m = self.store.all("matches")[0]
        self.assertEqual(K.tournament_key(t), t["id"])
        self.assertEqual(K.tournament_key(m), t["id"])
        self.assertEqual(K.match_key(m), m["id"])

    def test_aucun_nom_de_joueur_dans_les_cles(self):
        self.imp()
        out = json.dumps(prepare(self.store, "test"), ensure_ascii=False, default=sorted)
        for name in ("Alice", "Bob", "Chloé"):
            self.assertNotIn(name, out)


# =============================================================== T1.2 périmètres ====
class ControleAvantCalculTests(Base):
    def test_jeu_demande_different(self):
        self.imp()
        for ds in ("real", "simulation", "reference", None):
            with self.assertRaises(PrepareRefused) as cm:
                prepare(self.store, ds)
            self.assertTrue(cm.exception.problems[0].startswith("jeu de données"))

    def test_erreur_d_integrite_aucun_calcul(self):
        self.imp()
        m = self.store.all("matches")[0]
        self.store.put("matches", dict(m, id="m_copie"))                          # doublon actif injecté
        before = state(self.store)
        with self.assertRaises(PrepareRefused) as cm:
            prepare(self.store, "test", index=self.index)
        self.assertTrue(any("doublon actif" in p for p in cm.exception.problems))
        self.assertEqual(state(self.store), before)                               # rien n'est modifié

    def test_table_des_periodes_invalide(self):
        self.imp()
        p = dict(self.store.get("periods", "test-core-p1"), id="test-core-p2", start="pas une date")
        self.store.put("periods", p)
        with self.assertRaises(PrepareRefused) as cm:
            prepare(self.store, "test")
        self.assertTrue(any("période test-core-p2" in x for x in cm.exception.problems))

    def test_prepare_ne_modifie_rien(self):
        self.imp()
        before = state(self.store)
        prepare(self.store, "test", index=self.index)
        self.assertEqual(state(self.store), before)


class PerimetresTests(Base):
    def test_perimetres_d_un_tournoi(self):
        rep = self.imp()
        out = prepare(self.store, "test", index=self.index)
        self.assertEqual(sorted(out["scopes"]), ["test|core|test-core-p1|-|3|aucune",
                                                 "test|core|test-core-p1|swiss|3|aucune"])
        s = out["scopes"]["test|core|test-core-p1|swiss|3|aucune"]
        self.assertEqual((s["matches"], s["entries"], s["tournaments"]), (2, 0, 1))   # gagné et nul joué
        self.assertEqual(out["scopes"]["test|core|test-core-p1|-|3|aucune"]["entries"], 3)
        self.assertTrue(s["single_source"])
        self.assertEqual(s["sources"], ["ctk-manual"])
        for e in out["entries"].values():
            self.assertEqual(e["tournament"], rep["tournament_id"])
            self.assertEqual(e["archetype"]["archetype"], "non_classe")
        flags = sorted(f for m in out["matches"].values() for f in m["flags"])
        self.assertEqual(flags, ["draw_played"])

    def test_periode_d_un_match_egale_a_celle_de_ses_participations(self):
        self.store.put("periods", {"id": "test-core-p2", "format": "core", "start": "2026-11-15", "kind": "other",
                                   "label": "Période fictive 2", "source_url": "https://example.test/periodes",
                                   "source_checked_at": "2026-12-01", "checked_by": "tests", "note": None})
        self.imp()                                                                 # 6 décembre : période p2
        self.tournament("Coupe Gamma", "2026-11-02", players(4),
                        [{"round": 1, "a": "Joueur 01", "b": "Joueur 02", "result": "win", "games": [2, 0]}])
        out = prepare(self.store, "test")
        for m in out["matches"].values():
            per = out["scopes"][m["scope"]]["scope"]["period_id"]
            for eid in m["entries"]:
                self.assertEqual(out["scopes"][out["entries"][eid]["scope"]]["scope"]["period_id"], per)
        self.assertEqual({s["scope"]["period_id"] for s in out["scopes"].values()}, {"test-core-p1", "test-core-p2"})

    def test_melanges_refuses(self):
        self.store.put("periods", {"id": "test-core-p2", "format": "core", "start": "2026-11-15", "kind": "other",
                                   "label": "Période fictive 2", "source_url": "https://example.test/periodes",
                                   "source_checked_at": "2026-12-01", "checked_by": "tests", "note": None})
        self.imp(tournament={"structure": {"rounds": 6, "best_of": 3, "top_cut": 4}},
                 matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "games": [2, 1]},
                          {"round": 1, "phase": "top", "a": "Alice Martin", "b": "Chloé", "result": "win",
                           "games": [2, 0]}])
        self.tournament("Coupe BO1", "2026-12-02", players(2), [{"round": 1, "a": "Joueur 01", "b": "Joueur 02",
                                                                 "result": "win", "games": [1, 0]}], structure=BO1)
        self.tournament("Coupe Ancienne", "2026-11-02", players(2), [{"round": 1, "a": "Joueur 01",
                                                                      "b": "Joueur 02", "result": "win"}])
        self.tournament("Coupe Infinity", "2026-12-03", players(2), [{"round": 1, "a": "Joueur 01", "b": "Joueur 02",
                                                                      "result": "win"}], fmt="infinity")
        g = {sid: s["scope"] for sid, s in prepare(self.store, "test")["scopes"].items()}
        swiss3 = g["test|core|test-core-p2|swiss|3|aucune"]
        self.assertEqual(mixing([swiss3, swiss3]), [])                                   # un seul périmètre
        self.assertEqual(mixing([swiss3, g["test|core|test-core-p2|top|3|aucune"]]), ["melange_phases"])
        self.assertEqual(mixing([swiss3, g["test|core|test-core-p2|swiss|1|aucune"]]), ["melange_manches"])
        self.assertEqual(mixing([swiss3, g["test|core|test-core-p1|swiss|3|aucune"]]), ["melange_periodes"])
        self.assertEqual(mixing([swiss3, g["test|infinity|test-infinity-p1|swiss|3|aucune"]]),
                         ["melange_formats", "melange_periodes"])
        self.assertEqual(mixing([swiss3, g["test|core|test-core-p2|-|3|aucune"]]), ["melange_phases"])
        self.assertEqual(mixing([swiss3, dict(swiss3, definitions_version="v1")]), ["melange_definitions"])
        self.assertEqual(mixing([swiss3, dict(swiss3, dataset="real")]), ["melange_jeux"])
        self.assertEqual(mixing(list(g.values())), ["melange_formats", "melange_periodes", "melange_phases",
                                                    "melange_manches"])

    def test_bo_du_top_cut_distinct_du_bo_suisse(self):
        self.tournament("Coupe Mixte", "2026-12-02", players(4),
                        [{"round": 1, "a": "Joueur 01", "b": "Joueur 02", "result": "win", "games": [1, 0]},
                         {"round": 1, "phase": "top", "a": "Joueur 01", "b": "Joueur 03", "result": "win",
                          "games": [2, 1]}],
                        structure={"rounds": 6, "best_of": 1, "best_of_top": 3, "top_cut": 4})
        out = prepare(self.store, "test")
        self.assertEqual(sorted(out["scopes"]), ["test|core|test-core-p1|-|1|aucune",          # BO du tournoi
                                                 "test|core|test-core-p1|swiss|1|aucune",
                                                 "test|core|test-core-p1|top|3|aucune"])      # BO du Top Cut

    def test_identifiant_de_perimetre(self):
        s = {"dataset": "test", "format": "core", "period_id": "p", "phase": None, "best_of": 1,
             "definitions_version": "aucune"}
        self.assertEqual(scope_id(s), "test|core|p|-|1|aucune")

    def test_enregistrements_exclus_hors_perimetres(self):
        a = self.imp()
        bad = self.tournament("Import Errone", "2026-11-03", players(3), structure=BO1)
        reject_tournament(self.store, bad["tournament_id"], by="ctk", reason="import erroné")
        pend = run_import(self.store, self.index, doc(collected_at="2026-12-10", matches=[],
                          tournament={"date": "2026-12-09"}), now="2026-12-10")
        self.assertEqual(pend["tournament_status"], "pending_review")
        out = prepare(self.store, "test")
        self.assertEqual({e["tournament"] for e in out["entries"].values()}, {a["tournament_id"]})
        self.assertEqual(out["population"]["entries_excluded_by_reason"].get("tournament_rejected"), 3)
        self.assertEqual(out["population"]["entries_excluded_by_reason"].get("tournament_not_active"), 3)
        decide(self.store, pend["review"]["id"], "reject", by="ctk", note="doublon")
        self.assertEqual(check(self.store, self.index), [])

    def test_sources_multiples(self):
        self.imp()
        run_import(self.store, self.index, doc(collected_at="2026-12-10", source_id="test-api",
                                               source_ref="https://example.test/t/1"), now="2026-12-10")
        out = prepare(self.store, "test")
        s = out["scopes"]["test|core|test-core-p1|-|3|aucune"]
        self.assertEqual(s["sources"], ["ctk-manual", "test-api"])
        self.assertFalse(s["single_source"])

    def test_deterministe_quel_que_soit_l_ordre(self):
        self.imp()
        self.tournament("Coupe BO1", "2026-12-02", players(4), [{"round": 1, "a": "Joueur 01", "b": "Joueur 02",
                                                                 "result": "win", "games": [1, 0]}], structure=BO1)
        a = json.dumps(prepare(self.store, "test"), sort_keys=True, ensure_ascii=False)
        rnd = random.Random(7)
        for name, recs in list(self.store.t.items()):
            items = list(recs.items())
            rnd.shuffle(items)
            self.store.t[name] = dict(items)
        b = json.dumps(prepare(self.store, "test"), sort_keys=True, ensure_ascii=False)
        self.assertEqual(a, b)


# ============================================== période inconnue : plus de 10 % ====
class PeriodeInconnueTests(Base):
    """Cahier rev 84, « Règles de fiabilité », refus obligatoires : « période de méta inconnue
    pour plus de 10 % des données ». Comparaison exacte : 10 % admis, au-delà refusé."""

    def setup_core(self, known, unknown, date_unknown="2019-12-01"):
        self.tournament("Coupe Connue", "2026-11-01", players(known, "Connu"))
        if unknown:
            self.tournament("Coupe Sans Periode", date_unknown, players(unknown, "Inconnu"))
        return prepare(self.store, "test")

    def test_dix_pour_cent_exactement_admis(self):
        out = self.setup_core(18, 2)                                       # 2 / 20 = 10 %
        self.assertEqual(out["refused_formats"], {})
        self.assertTrue(all(s["refusals"] == [] for s in out["scopes"].values()))

    def test_au_dela_de_dix_pour_cent_refuse(self):
        out = self.setup_core(17, 2)                                       # 2 / 19 > 10 %
        self.assertEqual(out["refused_formats"], {"core": {"motif": "periode_inconnue",
                                                           "detail": {"entries": {"inconnues": 2, "total": 19}}}})
        self.assertTrue(all(s["refusals"] == ["periode_inconnue"] for s in out["scopes"].values()))

    def test_periode_non_verifiee_comptee_inconnue(self):
        out = self.setup_core(17, 2, date_unknown="2026-12-10")            # après verified_until (9 décembre)
        self.assertEqual(out["refused_formats"]["core"]["detail"]["entries"], {"inconnues": 2, "total": 19})

    def test_matchs_d_un_tournoi_sans_periode(self):
        self.imp()                                                          # 2 matchs comptés
        self.imp(collected_at="2026-12-09", tournament={"name": "Coupe Lointaine", "date": "2019-12-01",
                                                        "organizer": "Autre"})
        out = prepare(self.store, "test")
        self.assertEqual(out["refused_formats"]["core"]["detail"]["matches"], {"inconnues": 2, "total": 4})
        self.assertEqual(out["refused_formats"]["core"]["detail"]["entries"], {"inconnues": 3, "total": 6})

    def test_autres_formats_independants(self):
        self.tournament("Coupe Connue", "2026-11-01", players(10, "Connu"))
        self.tournament("Coupe Infinity", "2019-12-01", players(3, "Inf"), fmt="infinity")
        out = prepare(self.store, "test")
        self.assertEqual(sorted(out["refused_formats"]), ["infinity"])
        core = [s for s in out["scopes"].values() if s["scope"]["format"] == "core"]
        self.assertTrue(core and all(s["refusals"] == [] for s in core))

    def test_exclus_pour_un_autre_motif_hors_denominateur(self):
        self.tournament("Coupe Connue", "2026-11-01", players(18, "Connu"))
        bad = self.tournament("Coupe Rejetee", "2026-11-05", players(5, "Rej"))
        reject_tournament(self.store, bad["tournament_id"], by="ctk", reason="import erroné")
        self.tournament("Coupe Sans Periode", "2019-12-01", players(2, "Inconnu"))
        out = prepare(self.store, "test")                                   # 2 / 20 : le tournoi rejeté ne compte pas
        self.assertEqual(out["refused_formats"], {})


if __name__ == "__main__":
    unittest.main()
