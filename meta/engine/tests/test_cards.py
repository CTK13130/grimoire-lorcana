import hashlib
import os
import unittest

from meta.engine.cards import CardIndex, card_id, ckey, parse_line
from meta.engine.tests.helpers import FIX, card_index


class CardIdTests(unittest.TestCase):
    def setUp(self):
        self.ix = card_index()

    def test_identifiants_de_l_appli(self):
        self.assertIn("12-79", self.ix.by_id)
        self.assertIn("P3-49", self.ix.by_id)  # promo : préfixe de groupe promo, comme l'appli
        self.assertEqual(self.ix.by_id["12-49"]["name"], "Mme Indestructible")

    def test_ckey_regroupe_les_reimpressions(self):
        self.assertEqual(self.ix.ckey_of("1-23"), self.ix.ckey_of("9-3"))
        self.assertEqual(self.ix.ckey_of("12-79"), self.ix.ckey_of("P3-49"))
        self.assertNotEqual(self.ix.ckey_of("12-79"), self.ix.ckey_of("12-49"))

    def test_ckey_identique_a_l_appli(self):
        # appli : String(c.name+(c.ver?' - '+c.ver:'')).toLowerCase().replace(/\s+-\s+/g,' ').trim()
        self.assertEqual(ckey({"name": "Hadès", "version": "Roi de l'Olympe"}), "hadès roi de l'olympe")
        self.assertEqual(ckey({"name": "Lanterne", "version": ""}), "lanterne")

    def test_nom_francais_impression_canonique(self):
        cid, origin, why = self.ix.resolve("Stitch - Rock star")
        self.assertEqual((cid, origin, why), ("9-3", "resolved", None))

    def test_identifiant_original_conserve(self):
        cid, origin, _ = self.ix.resolve("Stitch - Rock star", "1-23")
        self.assertEqual((cid, origin), ("1-23", "source"))
        cid, origin, _ = self.ix.resolve("Lenny - Toy Binoculars", "P3-49")
        self.assertEqual((cid, origin), ("P3-49", "source"))

    def test_nom_anglais_par_identifiant_cardmarket(self):
        cid, origin, _ = self.ix.resolve("Lenny - Toy Binoculars")
        self.assertEqual(cid, "12-79")  # jamais 12-49 (Mme Indestructible) malgré la promo numérotée 49
        self.assertEqual(self.ix.resolve("Lantern")[0], "9-32")

    def test_sans_noms_anglais_la_carte_est_signalee(self):
        ix = card_index(with_en=False)
        cid, _, why = ix.resolve("Lantern")
        self.assertIsNone(cid)
        self.assertEqual(why, "carte inconnue")

    def test_carte_inconnue_jamais_inventee(self):
        cid, origin, why = self.ix.resolve("Carte Qui N'Existe Pas")
        self.assertIsNone(cid)
        self.assertEqual(why, "carte inconnue")

    def test_identifiant_incoherent_avec_le_nom(self):
        cid, _, why = self.ix.resolve("Lenny - Toy Binoculars", "12-49")
        self.assertIsNone(cid)
        self.assertIn("ne correspond pas", why)

    def test_nom_ambigu(self):
        # un même nom anglais relié à deux cartes françaises différentes : rien n'est deviné
        ix = CardIndex(
            [{"setCode": "1", "number": 1, "name": "Carte Un", "rarity": "Rare", "externalLinks": {"cardmarketId": 1}},
             {"setCode": "1", "number": 2, "name": "Carte Deux", "rarity": "Rare", "externalLinks": {"cardmarketId": 2}}],
            [{"fullName": "Same Name", "externalLinks": {"cardmarketId": 1}},
             {"fullName": "Same Name", "externalLinks": {"cardmarketId": 2}}])
        cid, _, why = ix.resolve("Same Name")
        self.assertIsNone(cid)
        self.assertIn("ambigu", why)

    def test_variantes_d_ecriture_reunies(self):
        ix = CardIndex([
            {"setCode": "1", "number": 5, "name": "Hadès", "version": "Roi de l'Olympe", "rarity": "Rare"},
            {"setCode": "9", "number": 5, "name": "Hades", "version": "Roi de l'Olympe", "rarity": "Rare"},
        ])
        self.assertEqual(ix.ckey_of("1-5"), ix.ckey_of("9-5"))
        self.assertEqual(ix.ckey_of("9-5"), "hadès roi de l'olympe")
        self.assertEqual(ix.resolve("Hadès - Roi de l'Olympe"), ("9-5", "resolved", None))

    def test_doublon_dans_la_base_refuse(self):
        c = {"setCode": "1", "number": 1, "name": "X", "rarity": "Rare"}
        with self.assertRaises(ValueError):
            CardIndex([c, dict(c)])

    def test_formats_de_lignes(self):
        self.assertEqual(parse_line("4 Lanterne"), (4, "Lanterne", None))
        self.assertEqual(parse_line("4x Lanterne"), (4, "Lanterne", None))
        self.assertEqual(parse_line("4 × Lanterne"), (4, "Lanterne", None))
        self.assertEqual(parse_line("Lanterne x3"), (3, "Lanterne", None))
        self.assertEqual(parse_line("2 Lenny - Jumelles jouet (12-79)"), (2, "Lenny - Jumelles jouet", "12-79"))
        self.assertIsNone(parse_line("# commentaire"))
        self.assertIsNone(parse_line("Personnages"))

    def test_decklist_agrege_et_signale(self):
        cards, unresolved, ignored = self.ix.parse_deck("2 Lanterne\n2 Lantern\n1 Inconnue\nActions")
        self.assertEqual(cards, [{"card_id": "9-32", "qty": 4, "id_origin": "resolved"}])
        self.assertEqual(len(unresolved), 1)
        self.assertEqual(ignored, ["Actions"])

    def test_card_id_fonction(self):
        self.assertEqual(card_id({"setCode": "2", "number": 18, "promoGrouping": "P1"}), "P1-18")
        self.assertEqual(card_id({"setCode": "9", "number": 3, "rarity": "Spécial"}), "S9-3")
        self.assertEqual(card_id({"setCode": "9", "number": 3, "rarity": "Rare"}), "9-3")


class BaseNonModifieeTests(unittest.TestCase):
    def test_le_moteur_ne_modifie_pas_la_base(self):
        p = os.path.join(FIX, "cards.json")
        def h_():
            with open(p, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        h = h_()
        ix = card_index()
        ix.parse_deck("4 Lanterne\n4 Inconnue")
        self.assertEqual(h, h_())


class BaseReelleTests(unittest.TestCase):
    """Contrôles sur la vraie base de cartes (en CI : cards.json de la branche data).
    Ignoré en local sans META_CARDS ; en CI, META_REQUIRE_REAL=1 transforme l'absence en échec."""

    def test_base_reelle(self):
        if not os.environ.get("META_CARDS") or not os.path.exists(os.environ["META_CARDS"]):
            if os.environ.get("META_REQUIRE_REAL") == "1":
                self.fail("META_REQUIRE_REAL=1 mais la vraie base de cartes est absente (META_CARDS)")
            self.skipTest("META_CARDS non défini (chemin de data/cards.json)")
        ix = CardIndex.load(os.environ["META_CARDS"])  # lève une erreur si un identifiant est en double
        self.assertGreater(len(ix.by_id), 1000)
        self.assertTrue(all(ix.ckey_of(c) for c in ix.by_id))
        for nm in ("Lenny - Jumelles jouet", "Stitch - Rock star", "Lanterne", "Hadès - Roi de l'Olympe", "Mickey Mouse - Détective"):
            self.assertIsNotNone(ix.resolve(nm)[0], nm)


if __name__ == "__main__":
    unittest.main()
