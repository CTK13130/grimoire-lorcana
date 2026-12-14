"""Étape 1, palier C, tâche C5 : rapport HTML construit à partir des deux fichiers seulement."""
import os
import re
import shutil
from unittest import mock

from meta.engine.stats import report as RP
from meta.engine.tests import demo
from meta.engine.tests.test_sorties import Base

import unittest


class RapportTests(Base):
    def page(self, **kw):
        self.write(**kw)
        return RP.render(self.out, kw.get("ds", "test"))

    def test_page_identique_a_entrees_identiques(self):
        a = self.page()
        self.assertEqual(a, RP.render(self.out, "test"))
        other = os.path.join(self.tmp, "db2")
        demo.build(other, "test", self.index)
        self.write(root=other, out=os.path.join(self.tmp, "s2"))
        self.assertEqual(a, RP.render(os.path.join(self.tmp, "s2"), "test"))

    def test_autonome_sans_script_ni_adresse(self):
        html = self.page()
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertNotRegex(html, r"(?i)<script|javascript:|\son[a-z]+\s*=")
        self.assertNotRegex(html, r"(?i)https?://|//[a-z0-9.-]+\.[a-z]{2,}/|<link|<img|@import|url\(")
        self.assertIn('name="viewport"', html)

    def test_aucune_donnee_personnelle(self):
        html = self.page()
        self.assertIsNone(re.search(r"(?<![0-9a-z])p_[0-9a-f]{16}|sans_pseudonyme:", html))
        for name in ("Alice", "Bob", "Chloé", "Suisse 01", "Ancien 01", "Infini 01"):
            self.assertNotIn(name, html)

    def test_mention_donnees_fictives_et_contenu(self):
        html = self.page()
        self.assertIn("Données fictives (test)", html)
        self.assertIn("Publication complète et valide", html)
        for word in ("tournament_rejected", "tournament_not_active", "no_period", "contested", "deck_not_conform",
                     "deck_incomplete", "no_deck", "periode_inconnue", "aucun indicateur"):
            self.assertIn(word, html)
        fake = self.fake_real()
        out = os.path.join(self.tmp, "reel")
        self.write(root=fake, ds="real", out=out)
        real = RP.render(out, "real")
        self.assertIn("Données réelles", real)
        self.assertNotIn("Données fictives", real)

    def test_lu_depuis_les_fichiers_seulement(self):
        self.write()
        shutil.rmtree(self.root)                                     # le dossier de données n'existe plus
        with mock.patch("meta.engine.store.Store.__init__", side_effect=AssertionError("dossier ouvert")):
            html = RP.render(self.out, "test")
        self.assertIn("Publication complète et valide", html)

    def test_enregistrements_et_motifs_separes(self):
        html = self.page()
        self.assertIn("Un même enregistrement peut porter plusieurs motifs", html)
        exp = self.read("meta-stats-expert.test.json")
        pop = exp["population"]
        n = pop["entries_total"] - pop["entries_counted"]
        m = sum(pop["entries_excluded_by_reason"].values())
        self.assertIn(f"{n} écartées, {m} motifs", html)
        core = exp["enregistrements_exclus"]["core"]["entries"]
        self.assertIn(f"<b>{core}</b> participations écartées", html)

    def test_publication_non_valide_signalee(self):
        self.write()
        os.remove(os.path.join(self.out, "meta-stats-expert.test.json"))
        html = RP.render(self.out, "test")
        self.assertIn("Publication non valide", html)


if __name__ == "__main__":
    unittest.main()
