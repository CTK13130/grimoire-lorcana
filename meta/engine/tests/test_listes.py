"""Étape 1, palier B (B3) : contrôle des 10 % de période inconnue sur les LISTES, distinct des
participations et des matchs ; seules les listes conformes comptent (A9) ; exclusions par jeu,
format et unité (A6). Cahier rev 84 : « période de méta inconnue pour plus de 10 % des données »,
« listes : uniquement les listes conformes pour toute analyse de deck »."""
import unittest

from meta.engine.stats.scope import prepare
from meta.engine.tests.helpers import DECK_FR, TmpMixin
from meta.engine.tests.test_indicateurs import players, tourn

INCOMPLETE = "4 Lanterne\n2 Carte Qui N'Existe Pas"


class ListesTests(TmpMixin, unittest.TestCase):
    def setup_lists(self, known_lists, unknown_lists, extra_known=300):
        """Listes conformes : known_lists dans un tournoi daté, unknown_lists dans un tournoi sans
        période. Des participations sans liste gardent participations et matchs sous 10 %."""
        tourn(self.store, self.index, "Coupe Connue", "2026-11-01",
              players(known_lists, "Liste", DECK_FR) + [{"player": f"Sans {i:03d}", "rank": 1000 + i}
                                                        for i in range(extra_known)])
        tourn(self.store, self.index, "Coupe Ancienne", "2019-12-01", players(unknown_lists, "Ancien", DECK_FR))
        return prepare(self.store, "test", index=self.index)

    def check_case(self, known, unknown, refused):
        out = self.setup_lists(known, unknown)
        det = out["refused_formats"].get("core", {}).get("detail", {})
        if refused:
            self.assertEqual(det, {"lists": {"inconnues": unknown, "total": known + unknown}})   # seules les listes
            self.assertTrue(all(s["refusals"] == ["periode_inconnue"] for s in out["scopes"].values()))
        else:
            self.assertEqual(out["refused_formats"], {})
        return out

    def test_juste_en_dessous(self):
        self.check_case(82, 9, False)                      # 9/91

    def test_dix_pour_cent_exactement(self):
        self.check_case(81, 9, False)                      # 9/90

    def test_juste_au_dessus(self):
        out = self.check_case(80, 9, True)                 # 9/89
        self.assertNotIn("entries", out["refused_formats"]["core"]["detail"])   # participations : 9/389

    def test_listes_non_conformes_hors_denominateur(self):
        # 9 listes conformes inconnues sur 90 : admis ; les listes incomplètes ou absentes ne comptent pas
        tourn(self.store, self.index, "Coupe Connue", "2026-11-01",
              players(81, "Liste", DECK_FR) + players(40, "Incomplete", INCOMPLETE)
              + [{"player": f"Sans {i:03d}", "rank": 900 + i} for i in range(300)])
        tourn(self.store, self.index, "Coupe Ancienne", "2019-12-01",
              players(9, "Ancien", DECK_FR) + players(30, "AncienInc", INCOMPLETE))
        out = prepare(self.store, "test", index=self.index)
        self.assertEqual(out["refused_formats"], {})                         # 9/90 sur les seules conformes
        lists_excl = out["excluded"]["core"]["lists"]
        self.assertEqual(lists_excl.get("deck_incomplete"), 40)               # motif conservé (comptées)
        self.assertEqual(lists_excl.get("no_deck"), 300)
        entries_excl = out["excluded"]["core"]["entries"]
        self.assertEqual(entries_excl.get("no_period"), 39)                   # participations du tournoi ancien

    def test_trois_unites_distinctes_et_sans_double_comptage(self):
        tourn(self.store, self.index, "Coupe Connue", "2026-11-01", players(4, "Liste", DECK_FR),
              [{"round": 1, "a": "Liste 001", "b": "Liste 002", "result": "win", "games": [2, 0]}])
        tourn(self.store, self.index, "Coupe Ancienne", "2019-12-01", players(4, "Ancien", DECK_FR),
              [{"round": 1, "a": "Ancien 001", "b": "Ancien 002", "result": "win", "games": [2, 0]},
               {"round": 1, "a": "Ancien 003", "b": "Ancien 004", "result": "win", "games": [2, 1]}])
        out = prepare(self.store, "test", index=self.index)
        self.assertEqual(out["refused_formats"]["core"]["detail"],
                         {"entries": {"inconnues": 4, "total": 8}, "matches": {"inconnues": 2, "total": 3},
                          "lists": {"inconnues": 4, "total": 8}})
        self.assertTrue(all(s["refusals"] == ["periode_inconnue"] for s in out["scopes"].values()))   # une fois

    def test_effectif_de_listes_par_perimetre(self):
        tourn(self.store, self.index, "Coupe Connue", "2026-11-01",
              players(5, "Liste", DECK_FR) + players(2, "Inc", INCOMPLETE) + players(3, "Sans"))
        out = prepare(self.store, "test", index=self.index)
        s = out["scopes"]["test|core|test-core-p1|-|3|aucune"]
        self.assertEqual((s["entries"], s["lists"]), (10, 5))
        self.assertEqual(out["excluded"]["core"]["lists"], {"deck_incomplete": 2, "no_deck": 3})


if __name__ == "__main__":
    unittest.main()
