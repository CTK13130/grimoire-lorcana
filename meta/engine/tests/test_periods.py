"""Étape 0 : périodes de méta et limite de vérification (verified_until), calculées à la lecture.

Toutes les périodes et limites utilisées ici sont FICTIVES (jeu « test ») : elles ne décrivent
aucune vraie sortie de chapitre.
"""
import io
import json
import os
import unittest
from contextlib import redirect_stdout

from meta.engine import cli
from meta.engine import periods as P
from meta.engine.importer import run_import
from meta.engine.integrity import check
from meta.engine.population import population
from meta.engine.store import Store
from meta.engine.tests.helpers import ROOT, TmpMixin, doc, new_store


def per(pid, start, fmt="core", **kw):
    p = {"id": pid, "format": fmt, "start": start, "kind": "chapter_release", "label": f"Fictive {pid}",
         "source_url": "https://example.test/sortie", "source_checked_at": "2026-12-01", "checked_by": "tests",
         "note": None}
    p.update(kw)
    return p


def cov(pid, until, fmt="core", **kw):
    p = {"id": pid, "format": fmt, "kind": "coverage", "verified_until": until,
         "source_url": "https://example.test/verification", "source_checked_at": "2026-12-08",
         "checked_by": "tests", "note": None}
    p.update(kw)
    return p


def tbl(periods, core_until=None, inf_until=None):
    t = {"core": {"periods": [], "verified_until": core_until}, "infinity": {"periods": [], "verified_until": inf_until}}
    for p in periods:
        t[p["format"]]["periods"].append(p)
    for f in t:
        t[f]["periods"].sort(key=lambda p: p["start"])
    return t


class AttributionTests(unittest.TestCase):
    def setUp(self):
        self.ps = [per("c1", "2026-01-10"), per("c2", "2026-03-01")]

    def test_bornes_avec_limite(self):
        t = tbl(self.ps, core_until="2026-06-30")
        cases = {"2026-01-09": (None, "no_period"), "2026-01-10": ("c1", None), "2026-02-28": ("c1", None),
                 "2026-03-01": ("c2", None), "2026-03-02": ("c2", None), "2026-06-30": ("c2", None),
                 "2026-07-01": (None, "period_unverified")}
        for date, want in cases.items():
            self.assertEqual(P.period_of({"format": "core", "date": date}, t), want, date)

    def test_tournoi_posterieur_a_la_limite_jamais_dans_la_derniere_periode(self):
        t = tbl(self.ps, core_until="2026-02-15")
        self.assertEqual(P.period_of({"format": "core", "date": "2026-02-15"}, t), ("c1", None))
        for date in ("2026-02-16", "2026-03-01", "2030-06-01"):
            self.assertEqual(P.period_of({"format": "core", "date": date}, t), (None, "period_unverified"), date)

    def test_format_sans_limite(self):
        t = tbl(self.ps)
        self.assertEqual(P.period_of({"format": "core", "date": "2026-02-01"}, t), ("c1", None))   # borné par c2
        for date in ("2026-03-01", "2026-03-02", "2030-06-01"):                                    # dernière période
            self.assertEqual(P.period_of({"format": "core", "date": date}, t), (None, "period_unverified"), date)

    def test_formats_separes_et_dates_invalides(self):
        t = tbl(self.ps, core_until="2026-12-31")
        self.assertEqual(P.period_of({"format": "infinity", "date": "2026-05-01"}, t), (None, "no_period"))
        self.assertEqual(P.period_of({"format": "other", "date": "2026-05-01"}, t), (None, "format_other"))
        for date in (None, "", "2026-02-30", "01/05/2026"):
            self.assertEqual(P.period_of({"format": "core", "date": date}, t), (None, "no_period"), date)


class TableTests(TmpMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.store = new_store(os.path.join(self.tmp, "p"), periods=False)

    def test_lignes_de_periode_invalides(self):
        bad = [per("a", "2026-01-01", source_url=None), per("b", "2026-02-01", source_url="http://x.test"),
               per("c", "2026-13-01"), per("d", "2026-04-01", format="standard"), per("e", "2026-05-01", kind="?"),
               per("f", "2026-06-01", checked_by=""), per("g", "2026-07-01"), per("h", "2026-07-01"),
               per("i", "2026-08-01", checked_by=42), per("j", "2026-09-01", verified_until="2026-12-01"),
               per("k", "2026-10-01", source_url="https://")]
        for p in bad:
            self.store.put("periods", p)
        errs = P.validate_table(self.store)
        for pid in "abcdefhijk":
            self.assertTrue(any(f"période {pid} " in e for e in errs), pid)
        self.assertFalse(any("période g " in e for e in errs))
        with self.assertRaises(P.PeriodTableError):
            population(self.store, dataset="test")              # jamais utilisée à moitié
        self.assertTrue(set(errs) <= set(check(self.store, self.index)))

    def test_limites_invalides(self):
        cases = {
            "source": (cov("v1", "2026-06-30", source_url=None), "champ source_url manquant"),
            "personne": (cov("v2", "2026-06-30", checked_by=""), "champ checked_by manquant"),
            "date absente": (cov("v3", None), "champ verified_until manquant"),
            "date invalide": (cov("v4", "2026-06-31"), "verified_until invalide"),
            "postérieure": (cov("v5", "2027-01-01"), "postérieure à la date de vérification"),
            "start": (cov("v6", "2026-06-30", start="2026-01-01"), "n'a pas de start"),
            "vérification": (cov("v7", "2026-06-30", source_checked_at="31/12/2026"), "source_checked_at invalide"),
        }
        for what, (row, msg) in cases.items():
            errs = P.validate_period(row)
            self.assertTrue(any(msg in e for e in errs), (what, errs))
        self.assertEqual(P.validate_period(cov("ok", "2026-06-30")), [])
        self.store.put("periods", cov("vc1", "2026-06-30"))
        self.store.put("periods", cov("vc2", "2026-07-31"))
        self.assertTrue(any("deuxième limite de vérification pour core" in e for e in P.validate_table(self.store)))

    def test_dates_de_verification_futures_et_verificateur(self):
        today = "2026-12-10"
        cases = [
            (per("p1", "2026-01-01", source_checked_at="2026-12-11"), "source_checked_at dans le futur"),
            (cov("c1", "2026-12-11", source_checked_at="2026-12-11"), "dans le futur"),
            (per("p2", "2026-01-01", checked_by="x"), "trop court"),
            (per("p3", "2026-01-01", checked_by=" Ctk "), "espaces"),
            (per("p4", "2026-01-01", checked_by="   "), "champ checked_by manquant"),
            (cov("c2", "2026-12-10", checked_by="A"), "trop court"),
        ]
        for row, msg in cases:
            errs = P.validate_period(row, today=today)
            self.assertTrue(any(msg in e for e in errs), (row["id"], errs))
        self.assertEqual(P.validate_period(per("ok", "2026-01-01", source_checked_at="2026-12-10", checked_by="Ctk"),
                                           today=today), [])
        self.assertEqual(P.validate_period(cov("okc", "2026-12-10", source_checked_at="2026-12-10"), today=today), [])
        self.assertEqual(P.validate_period(per("fut", "2027-03-01"), today=today), [])   # sortie annoncée : admise

    def test_table_vide_et_format_other(self):
        run_import(self.store, self.index, doc())
        run_import(self.store, self.index, doc(collected_at="2026-12-10",
                                               tournament={"name": "Grand Prix Saphir", "format": "other", "date": "2026-11-01"}))
        pop = population(self.store, dataset="test")
        reasons = {r for s in pop["entries"].values() for r in s["reasons"]}
        self.assertIn("no_period", reasons)
        self.assertIn("format_other", reasons)
        self.assertEqual(sum(s["counted"] for s in pop["entries"].values()), 0)
        self.assertEqual(sum(s["counted"] for s in pop["matches"].values()), 0)

    def test_modifier_la_table_ou_la_limite_ne_reecrit_rien(self):
        run_import(self.store, self.index, doc())                 # tournoi du 2026-12-06
        tid = self.store.all("tournaments")[0]["id"]
        self.assertNotIn("period_id", self.store.get("tournaments", tid))
        snap = lambda: json.dumps({k: self.store.t[k] for k in ("tournaments", "entries", "matches")}, sort_keys=True)
        before = snap()

        def periods_of_entries():
            return {s["period_id"] for s in population(self.store, dataset="test")["entries"].values()}

        def reasons_of_entries():
            return {r for s in population(self.store, dataset="test")["entries"].values() for r in s["reasons"]}

        self.store.put("periods", per("c1", "2026-01-01"))
        self.assertEqual(periods_of_entries(), {None})            # sans limite : dernière période non bornée
        self.assertIn("period_unverified", reasons_of_entries())
        self.store.put("periods", cov("vc", "2026-12-05"))
        self.assertIn("period_unverified", reasons_of_entries())   # tournoi postérieur à la limite
        self.store.put("periods", cov("vc", "2026-12-06"))
        self.assertEqual(periods_of_entries(), {"c1"})            # limite relevée au jour du tournoi
        self.store.put("periods", per("c2", "2026-12-06"))        # jour du tournoi : nouvelle période
        self.assertEqual(periods_of_entries(), {"c2"})
        self.assertEqual(snap(), before)                         # aucun enregistrement réécrit

    def test_cli_periods(self):
        self.store.put("periods", per("c1", "2026-01-01"))
        self.store.put("periods", cov("vc", "2026-12-08"))
        run_import(self.store, self.index, doc())
        self.store.save()
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli.main(["--db", self.store.root, "periods"]), 0)
        out = json.loads(buf.getvalue())
        self.assertEqual(out["tournaments_by_period"], {"c1": 1})
        self.assertEqual(out["verified_until"], {"core": "2026-12-08", "infinity": None})


class TableReelleTests(unittest.TestCase):
    def test_table_de_meta_db_valide(self):
        s = Store(os.path.join(ROOT, "meta", "db"))
        self.assertEqual(P.validate_table(s), [])
        for p in s.all("periods"):                               # toute ligne réelle cite sa source officielle
            self.assertTrue(p["source_url"].startswith("https://"))
            self.assertTrue(p["checked_by"])


if __name__ == "__main__":
    unittest.main()
