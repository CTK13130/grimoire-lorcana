"""Étape 1, palier C, tâche C2 : écriture des deux fichiers (D1, D3, D4, D6, D7, D8), noms,
cloisons, écriture par paire et reprise après interruption.
Jeux fictifs en dossiers temporaires seulement ; le vrai meta/db n'est jamais calculé."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from meta.engine.store import Store
from meta.engine.stats import fingerprints as F
from meta.engine.stats import output as O
from meta.engine.stats import reader as RD
from meta.engine.stats import reliability as REL
from meta.engine.stats import sample as S
from meta.engine.stats.scope import prepare
from meta.engine.tests import demo
from meta.engine.tests import helpers as H

SHARE = {"L07.refus.1": False, "L07.refus.2": False, "L07.remarque": False}
BO1 = "|core|test-core-p1|-|1|aucune"


class Base(unittest.TestCase):
    """Dossier de démonstration fictif ; un faux meta/db « real » sur demande (FakeRealDb)."""

    def setUp(self):
        self.real_before = H.real_db_fingerprint()
        self.tmp = tempfile.mkdtemp(prefix="palier-c-")
        os.environ["META_PSEUDO_KEY"] = H.KEY
        self.index = H.card_index()
        self.root = os.path.join(self.tmp, "db")
        demo.build(self.root, "test", self.index)
        self.out = os.path.join(self.tmp, "sortie")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.assertEqual(H.real_db_fingerprint(), self.real_before, "le vrai meta/db a été modifié")

    def fake_real(self):
        """Faux meta/db « real » (dossier temporaire ; dataset.REAL_DB redirigé pendant le test)."""
        ctx = H.FakeRealDb(self.tmp)
        ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        demo.build(ctx.path, "real", self.index)
        return ctx.path

    def prep(self, root, ds):
        return prepare(Store(root), ds, index=self.index)

    def ind(self, root, ds, iid="meta.share[demo]", answers=None, prep=None, **over):
        """Indicateur fictif passé au moteur de fiabilité du palier B (aucun calcul de module)."""
        prep = prep or self.prep(root, ds)
        sid = ds + BO1
        eids = sorted(k for k, e in prep["entries"].items() if e["scope"] == sid)
        sample = S.build(prep, unit="participations", observations=eids)
        sample.update({"G_T_eff": "20", "G_P_eff": "20", "part_premiere_personne": "1/4"})
        d = {"id": iid, "name": "Indicateur fictif", "estimand": "quantité fictive", "nature": "observe",
             "method": {"code": "demo", "description": "méthode fictive"}, "scope_ids": [sid], "sample": sample,
             "counts": {"effectif": 2, "sur": 3}, "value": "2/3", "effectif_minimum": 200,
             "answers": dict(SHARE) if answers is None else answers}
        d.update(over)
        return REL.evaluate(d, prep)

    def read(self, name, out=None):
        with open(os.path.join(out or self.out, name), encoding="utf-8") as f:
            return json.load(f)

    def write(self, indicators=(), root=None, ds="test", **kw):
        return O.write(root or self.root, self.index, kw.pop("out", self.out), ds, indicators, **kw)


# ============================================================ noms et jeux (D4, B2) ====
class NomsTests(Base):
    def test_noms_par_jeu(self):
        self.assertEqual(O.file_names("real"), {"public": "meta-stats.json", "expert": "meta-stats-expert.json",
                                                "journal": ".meta-stats.ecriture.json"})
        self.assertEqual(O.file_names("test")["public"], "meta-stats.test.json")
        self.assertEqual(O.file_names("simulation")["expert"], "meta-stats-expert.simulation.json")
        for ds in ("reference", "autre", None):
            with self.assertRaises(O.OutputRefused):
                O.file_names(ds)
        self.assertEqual(RD.names("test"), O.file_names("test"))            # deux codes, mêmes noms

    def test_jeu_test_ecrit_des_noms_suffixes(self):
        res = self.write()
        self.assertEqual(sorted(os.listdir(self.out)), ["meta-stats-expert.test.json", "meta-stats.test.json"])
        self.assertEqual(res["fichiers"], ["meta-stats.test.json", "meta-stats-expert.test.json"])

    def test_simulation_dans_un_dossier_temporaire(self):
        root = os.path.join(self.tmp, "sim")
        demo.build(root, "simulation", self.index)
        self.write(root=root, ds="simulation")
        self.assertEqual(sorted(os.listdir(self.out)), ["meta-stats-expert.simulation.json",
                                                        "meta-stats.simulation.json"])

    def test_noms_sans_suffixe_seulement_pour_le_vrai_chemin(self):
        fake = self.fake_real()
        self.write(root=fake, ds="real")
        self.assertEqual(sorted(os.listdir(self.out)), ["meta-stats-expert.json", "meta-stats.json"])
        with self.assertRaises(O.OutputRefused) as cm:                     # dossier « test » lu comme real
            self.write(ds="real", out=os.path.join(self.tmp, "autre"))
        self.assertIn("B1", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "autre", "meta-stats.json")))

    def test_aucun_parametre_de_nom(self):
        import inspect
        for fn in (O.write, O.assemble):
            self.assertFalse({"name", "nom", "names", "filename"} & set(inspect.signature(fn).parameters), fn)

    def test_reference_refuse(self):
        with self.assertRaises(O.OutputRefused):
            self.write(ds="reference")
        self.assertFalse(os.path.exists(self.out) and os.listdir(self.out))


# ===================================================== contenu des fichiers (D1, D3, D7, D8) ====
class ContenuTests(Base):
    def test_fichier_publiable_minimal(self):
        self.write()
        pub = self.read("meta-stats.test.json")
        self.assertEqual(set(pub), {"fichier", "format", "jeu", "moteur", "empreintes", "execution_sha256",
                                    "regles_de_lecture", "indicateurs"})
        self.assertEqual((pub["fichier"], pub["format"], pub["jeu"], pub["indicateurs"]), ("meta-stats", 1, "test", []))
        self.assertEqual(set(pub["empreintes"]), {"meta_db_sha256", "cartes_sha256", "grille_sha256", "registre_sha256",
                                                  "politique_population_sha256", "table_periodes_sha256"})
        exp = self.read("meta-stats-expert.test.json")
        for k, v in pub["empreintes"].items():                              # en-tête expert : les mêmes, et plus
            self.assertEqual(exp["empreintes"][k], v, k)
        self.assertEqual(pub["moteur"]["version"], "0.2.0-preview.3")
        self.assertEqual(pub["moteur"]["canal"], "preview")
        for k in ("perimetres", "exclusions", "enregistrements_exclus", "population", "politique_population"):
            self.assertNotIn(k, pub)                                         # D1 : rien de descriptif
        txt = json.dumps(pub)
        for k in ("exclude_contested", "entries_counted", "participations", "no_period"):
            self.assertNotIn(k, txt)                                         # ni politique ni effectifs recopiés

    def test_fichier_expert_complet(self):
        self.write()
        exp = self.read("meta-stats-expert.test.json")
        self.assertEqual(exp["fichier"], "meta-stats-expert")
        self.assertEqual(exp["empreintes"]["meta_db_sha256"], F.db_fingerprint(self.root))
        self.assertEqual(exp["formats_refuses"]["infinity"]["motif"], "periode_inconnue")
        ids = [p["id"] for p in exp["perimetres"]]
        self.assertEqual(ids, sorted(ids))
        self.assertIn("test" + BO1, ids)
        self.assertEqual(exp["fichier_publiable_sha256"],
                         F.file_sha256(os.path.join(self.out, "meta-stats.test.json")))
        self.assertEqual(exp["exclusions"]["core"]["entries"]["tournament_rejected"], 3)

    def test_inputs_completes_par_indicateur(self):                              # D3 et décision 5
        r = self.ind(self.root, "test")
        anec = self.ind(self.root, "test", iid="meta.share[anec]", effectif_minimum=10)
        self.write([r, anec])
        pub = self.read("meta-stats.test.json")
        exp = self.read("meta-stats-expert.test.json")
        inp = pub["indicateurs"][0]["inputs"]
        for k in ("meta_db_sha256", "cartes_sha256", "politique_population_sha256", "table_periodes_sha256",
                  "grille_sha256", "registre_sha256"):
            self.assertEqual(inp[k], pub["empreintes"][k], k)
            self.assertEqual(exp["indicateurs"][0]["inputs"][k], pub["empreintes"][k], k)
        self.assertEqual(inp["politique_population_sha256"], F.sha_obj(exp["politique_population"]))
        self.assertEqual(inp["meta_db_sha256"], pub["empreintes"]["meta_db_sha256"])
        self.assertEqual(inp["cartes_sha256"], self.index.identity_sha256)
        self.assertEqual(inp["grille_sha256"], pub["empreintes"]["grille_sha256"])
        self.assertEqual(inp["moteur"]["code_sha256"], pub["moteur"]["code_sha256"])

    def test_chaque_indicateur_dans_un_seul_fichier(self):                       # D7
        faible = self.ind(self.root, "test")
        anec = self.ind(self.root, "test", iid="meta.share[anec]", effectif_minimum=10)
        refus = self.ind(self.root, "test", iid="deck.core[A]", answers={})
        self.write([faible, anec, refus])
        pub, exp = self.read("meta-stats.test.json"), self.read("meta-stats-expert.test.json")
        self.assertEqual([i["id"] for i in pub["indicateurs"]], ["meta.share[demo]"])
        self.assertEqual([i["id"] for i in exp["indicateurs"]], ["deck.core[A]", "meta.share[anec]"])

    def test_regles_de_lecture(self):                                             # D8
        self.write()
        rules = self.read("meta-stats.test.json")["regles_de_lecture"]
        self.assertEqual(rules, RD.expected_rules())
        self.assertEqual(rules["lecteurs"]["coach"]["complements"], {"perf.wr": "perf.pilot_level"})
        self.assertNotIn("perf.pilot_level", rules["lecteurs"]["coach"]["liste_blanche"])
        self.assertEqual(rules["niveaux_admis"], ["faible", "moyenne", "bonne"])
        txt = json.dumps(rules, ensure_ascii=False)
        for cahier in ("toujours avec", "u ≤", "Jamais", "Coach et Meta Evolution"):
            self.assertNotIn(cahier, txt)                                         # aucune recopie du cahier

    def test_aucune_cle_de_personne_ni_nom(self):
        self.write([self.ind(self.root, "test")])
        for f in os.listdir(self.out):
            with open(os.path.join(self.out, f), encoding="utf-8") as fh:
                txt = fh.read()
            self.assertIsNone(RD.PERSON.search(txt), f)
            for name in ("Alice", "Bob", "Chloé", "Suisse 01", "Ancien"):
                self.assertNotIn(name, txt, f)

    def test_droits_de_lecture(self):
        self.write()
        for f in os.listdir(self.out):
            self.assertEqual(os.stat(os.path.join(self.out, f)).st_mode & 0o777, 0o644, f)


# ======================================================================= cloisons ====
class CloisonsTests(Base):
    def test_destination_recalculee(self):
        anec = self.ind(self.root, "test", effectif_minimum=10)
        menteur = dict(anec, destination="public")
        self.write([menteur])
        self.assertEqual(self.read("meta-stats.test.json")["indicateurs"], [])
        self.assertEqual(len(self.read("meta-stats-expert.test.json")["indicateurs"]), 1)

    def test_exploratoire_et_refus_jamais_publiables(self):
        expl = self.ind(self.root, "test", iid="matchup.estimated[A][B]",
                        answers={f"L06.refus.{k}": False for k in (1, 2, 3, 4)})
        self.assertEqual(expl["indicator"]["status"], "exploratoire")
        self.write([expl])
        self.assertEqual(self.read("meta-stats.test.json")["indicateurs"], [])

    def test_ligne_20_toujours_refusee(self):
        r = self.ind(self.root, "test", iid="matchup.ev_observed[A]",
                     answers={"L20.refus.1": False, "L20.refus.2": False, "L20.remarque": False},
                     components=["moyenne", "faible"])
        self.assertEqual(r["indicator"]["refusal"]["code"], "regle_non_validee")
        self.write([r])
        self.assertEqual(self.read("meta-stats.test.json")["indicateurs"], [])
        self.assertEqual(self.read("meta-stats-expert.test.json")["indicateurs"][0]["refusal"]["code"],
                         "regle_non_validee")

    def test_blocage_du_registre_rejoue(self):
        """Un ev_observed forgé « publiable faible » est refusé par l'écrivain (D8 : la liste blanche
        ne lève aucun blocage)."""
        base = self.ind(self.root, "test")["indicator"]
        forged = dict(base, id="matchup.ev_observed[A]", module=4)
        with self.assertRaises(O.OutputRefused) as cm:
            self.write([forged])
        self.assertIn("en attente d'interprétation (regle_non_validee)", str(cm.exception))
        self.assertNotIn("B5", str(cm.exception))                     # refusé avant écriture, pas à la relecture
        for iid, mod in (("perf.compare[A][B]", 5), ("deck.core[A]", 2), ("evo.slope[A]", 6)):
            with self.assertRaises(O.OutputRefused, msg=iid):
                self.write([dict(base, id=iid, module=mod)])
        self.assertFalse(os.path.exists(self.out) and os.listdir(self.out))

    def test_b3_chaque_controle(self):
        """Chaque contrôle de rattachement, violé seul, est signalé par son propre motif."""
        prep = self.prep(self.root, "test")
        run = F.inputs(Store(self.root), self.index, prep)
        ind = self.ind(self.root, "test", prep=prep)["indicator"]
        self.assertEqual(O._b3_rattachement(ind, prep, run), [])
        cases = {
            "absent de cette exécution": dict(ind, scope=dict(ind["scope"], period_id="periode-inventee")),
            "exclusions différentes": dict(ind, excluded={"entries": {"no_period": 99}, "matches": {}, "lists": {}}),
            "effectif du périmètre différent": dict(ind, sample=dict(ind["sample"], participations_perimetre=999)),
            "grille_sha256 différent": dict(ind, inputs=dict(ind["inputs"], grille_sha256="0" * 64)),
            "registre_sha256 différent": dict(ind, inputs=dict(ind["inputs"], registre_sha256="0" * 64)),
            "moteur différent": dict(ind, inputs=dict(ind["inputs"], moteur=dict(ind["inputs"]["moteur"],
                                                                                code_sha256="0" * 64))),
            "meta_db_sha256 d'une autre exécution": dict(ind, inputs=dict(ind["inputs"], meta_db_sha256="0" * 64)),
            "politique_population_sha256 d'une autre exécution": dict(ind, inputs=dict(
                ind["inputs"], politique_population_sha256="0" * 64)),
            "table_periodes_sha256 d'une autre exécution": dict(ind, inputs=dict(
                ind["inputs"], table_periodes_sha256="0" * 64)),
            "sans périmètre unique": dict(ind, scope=None),
        }
        for word, bad in cases.items():
            probs = O._b3_rattachement(bad, prep, run)
            self.assertEqual(len(probs), 1, (word, probs))
            self.assertIn(word, probs[0])

    def test_revalidation(self):
        bad = dict(self.ind(self.root, "test")["indicator"], name="Résultat garanti")
        with self.assertRaises(O.OutputRefused):
            self.write([bad])

    def test_doublon_refuse(self):
        r = self.ind(self.root, "test")
        with self.assertRaises(O.OutputRefused):
            self.write([r, r])

    def test_indicateur_d_une_autre_execution(self):
        r = self.ind(self.root, "test")
        other = dict(r["indicator"], inputs=dict(r["indicator"]["inputs"], meta_db_sha256="0" * 64))
        with self.assertRaises(O.OutputRefused) as cm:
            self.write([other])
        self.assertIn("B3", str(cm.exception))

    def test_ordre_de_la_liste_sans_effet(self):
        rs = [self.ind(self.root, "test"), self.ind(self.root, "test", iid="meta.share[b]"),
              self.ind(self.root, "test", iid="deck.core[A]", answers={})]
        self.write(rs)
        a = {f: F.file_sha256(os.path.join(self.out, f)) for f in os.listdir(self.out)}
        self.write(list(reversed(rs)), out=os.path.join(self.tmp, "s2"))
        b = {f: F.file_sha256(os.path.join(self.tmp, "s2", f)) for f in os.listdir(os.path.join(self.tmp, "s2"))}
        self.assertEqual(a, b)


# ===================================================== dossier de sortie (D6) ====
class DossierDeSortieTests(Base):
    def test_jamais_dans_le_depot(self):
        for rel in ("", "meta", "meta/db", "www", "www/data", "meta/engine/stats", "sortie-locale"):
            p = os.path.join(O.REPO_ROOT, rel)
            self.assertIsNotNone(O.out_dir_problem(p), rel)
            with self.assertRaises(O.OutputRefused):
                self.write(out=p)
        self.assertIn("www/", O.out_dir_problem(os.path.join(O.REPO_ROOT, "www")))
        self.assertIsNone(O.out_dir_problem(self.out))

    def test_lien_symbolique_vers_le_depot(self):
        link = os.path.join(self.tmp, "lien")
        os.symlink(os.path.join(O.REPO_ROOT, "www"), link)
        with self.assertRaises(O.OutputRefused):
            self.write(out=link)

    def test_ecrasement_seulement_sur_demande(self):
        self.write()
        before = {f: F.file_sha256(os.path.join(self.out, f)) for f in os.listdir(self.out)}
        with self.assertRaises(O.OutputRefused):
            self.write([self.ind(self.root, "test")])
        self.assertEqual({f: F.file_sha256(os.path.join(self.out, f)) for f in os.listdir(self.out)}, before)
        self.write([self.ind(self.root, "test")], replace=True)
        self.assertEqual(len(self.read("meta-stats.test.json")["indicateurs"]), 1)

    def test_refus_rien_ecrit(self):
        with self.assertRaises(O.OutputRefused):
            self.write([dict(self.ind(self.root, "test")["indicator"], name="garanti")])
        self.assertFalse(os.path.exists(self.out) and os.listdir(self.out))

    def test_dossier_de_donnees_jamais_modifie(self):
        before = {f: F.file_sha256(os.path.join(self.root, f)) for f in sorted(os.listdir(self.root))}
        self.write([self.ind(self.root, "test")])
        self.assertEqual({f: F.file_sha256(os.path.join(self.root, f)) for f in sorted(os.listdir(self.root))}, before)

    def test_chemin_resolu_une_seule_fois(self):
        """Un lien vers le dossier de données, redirigé pendant l'exécution, ne change ni le dossier
        lu ni le dossier contrôlé : tout part du chemin résolu au début."""
        other = os.path.join(self.tmp, "autre-db")
        demo.build(other, "test", self.index)
        H_imp = __import__("meta.engine.importer", fromlist=["run_import"])
        s = Store(other)
        H_imp.run_import(s, self.index, H.doc(collected_at="2026-12-08", tournament={
            "name": "Coupe Bonus", "date": "2026-11-28", "structure": {"rounds": 5, "best_of": 1, "top_cut": 0}},
            entries=demo.players(3, "Bonus"), matches=[]), now="2026-12-09")
        s.save()
        self.assertNotEqual(F.db_fingerprint(other), F.db_fingerprint(self.root))
        link = os.path.join(self.tmp, "lien-db")
        os.symlink(self.root, link)
        real_fp, seen = F.db_fingerprint, []

        def swap_after_first(path):
            seen.append(path)
            fp = real_fp(path)
            if len(seen) == 1:                                     # le lien change juste après le début
                os.remove(link)
                os.symlink(other, link)
            return fp
        with mock.patch.object(F, "db_fingerprint", side_effect=swap_after_first):
            self.write(root=link)
        self.assertTrue(all(p == os.path.realpath(self.root) for p in seen), seen)
        pub = self.read("meta-stats.test.json")
        self.assertEqual(pub["empreintes"]["meta_db_sha256"], real_fp(self.root))

    def test_chemin_resolu_transmis_a_b1_et_b2(self):
        """Lien vers le (faux) meta/db « real » : B1 et B2 reçoivent le chemin résolu."""
        fake = self.fake_real()
        link = os.path.join(self.tmp, "lien-reel")
        os.symlink(fake, link)
        D = __import__("meta.engine.dataset", fromlist=["x"])
        with mock.patch("meta.engine.stats.scope.require_dataset", wraps=D.require_dataset) as b1, \
                mock.patch.object(O.D, "is_real_db", wraps=D.is_real_db) as b2:
            self.write(root=link, ds="real")
        self.assertEqual(b1.call_args[0][0].root, os.path.realpath(fake))
        seen = {c[0][0] for c in b2.call_args_list}                          # B1 et B2 : même chemin résolu
        self.assertEqual(seen, {os.path.realpath(fake)})
        self.assertEqual(sorted(os.listdir(self.out)), ["meta-stats-expert.json", "meta-stats.json"])

    def test_dossier_de_donnees_avec_ecriture_interrompue(self):
        with open(os.path.join(self.root, "_commit.json"), "w") as f:
            f.write('{"replace": []}')
        with self.assertRaises(O.OutputRefused) as cm:
            self.write()
        self.assertIn("interrompue", str(cm.exception))
        self.assertTrue(os.path.exists(os.path.join(self.root, "_commit.json")))   # jamais « réparé » en lecture


# =============================================== écriture par paire et interruption ====
class Crash(BaseException):
    """Arrêt brutal simulé : aucune clause « except Exception » ne l'intercepte."""


class InterruptionTests(Base):
    def crash_on(self, fn_name, nth):
        real = getattr(O, fn_name)
        calls = {"n": 0}

        def wrapper(*a, **k):
            calls["n"] += 1
            if calls["n"] == nth:
                raise Crash()
            return real(*a, **k)
        return mock.patch.object(O, fn_name, side_effect=wrapper)

    def test_interruption_entre_les_deux_renommages(self):
        self.write()                                                              # publication valide
        old_pub = F.file_sha256(os.path.join(self.out, "meta-stats.test.json"))
        with self.crash_on("_rename", 3):                                         # journal, expert, [publiable]
            with self.assertRaises(Crash):
                self.write([self.ind(self.root, "test")], replace=True)
        self.assertTrue(os.path.exists(os.path.join(self.out, ".meta-stats.test.ecriture.json")))
        self.assertEqual(F.file_sha256(os.path.join(self.out, "meta-stats.test.json")), old_pub)   # ancien publiable
        probs = RD.verify_publication(self.out, "test")
        self.assertTrue(probs and "incomplète" in probs[0])
        with self.assertRaises(RD.ReadRefused):
            RD.lire("coach", os.path.join(self.out, "meta-stats.test.json"), dataset="test")
        res = O.recover(self.out, "test")                                         # reprise en avant
        self.assertEqual(res["etat"], "terminee")
        self.assertEqual(RD.verify_publication(self.out, "test"), [])
        self.assertEqual(len(self.read("meta-stats.test.json")["indicateurs"]), 1)

    def test_interruption_avec_temporaire_perdu(self):
        self.write()
        with self.crash_on("_rename", 3):
            with self.assertRaises(Crash):
                self.write([self.ind(self.root, "test")], replace=True)
        for f in os.listdir(self.out):
            if f.startswith(".meta-stats.test.json.") and f.endswith(".tmp"):
                os.remove(os.path.join(self.out, f))
        res = O.recover(self.out, "test")
        self.assertEqual(res["etat"], "annulee")
        self.assertEqual(sorted(os.listdir(self.out)), [])                       # aucune publication plutôt qu'une fausse
        self.assertTrue(RD.verify_publication(self.out, "test"))

    def test_interruption_avant_le_journal(self):
        self.write()
        before = {f: F.file_sha256(os.path.join(self.out, f)) for f in os.listdir(self.out)}
        with self.crash_on("_write_temp", 2):
            with self.assertRaises(Crash):
                self.write([self.ind(self.root, "test")], replace=True)
        finals = {f: F.file_sha256(os.path.join(self.out, f)) for f in os.listdir(self.out) if not f.startswith(".")}
        self.assertEqual(finals, before)                                          # ancienne paire intacte
        self.assertEqual(RD.verify_publication(self.out, "test"), [])
        self.assertTrue(any(f.endswith(".tmp") for f in os.listdir(self.out)))
        self.assertEqual(O.recover(self.out, "test")["etat"], "rien")
        self.assertFalse(any(f.endswith(".tmp") for f in os.listdir(self.out)))

    def test_ecriture_suivante_reprend_d_abord(self):
        with self.crash_on("_rename", 3):
            with self.assertRaises(Crash):
                self.write()
        res = self.write(replace=True)
        self.assertEqual(res["reprise"]["etat"], "terminee")
        self.assertEqual(RD.verify_publication(self.out, "test"), [])

    def test_journal_supprime_a_la_main(self):
        """Paire mélangée sans journal : verify_publication la refuse (empreinte croisée)."""
        self.write()
        with self.crash_on("_rename", 3):
            with self.assertRaises(Crash):
                self.write([self.ind(self.root, "test")], replace=True)
        os.remove(os.path.join(self.out, ".meta-stats.test.ecriture.json"))
        probs = RD.verify_publication(self.out, "test")
        self.assertTrue(any("ne correspond pas" in p or "exécutions différentes" in p for p in probs), probs)

    def test_b5_plante_pendant_la_relecture(self):
        """B5 qui lève une exception au lieu de répondre : la publication n'est jamais tenue pour
        valide (journal conservé), le Coach refuse de la lire, la reprise la vérifie de nouveau."""
        self.write()
        with mock.patch.object(O, "_b5_relecture", side_effect=RuntimeError("relecture impossible")):
            with self.assertRaises(RuntimeError):
                self.write([self.ind(self.root, "test")], replace=True)
        self.assertTrue(os.path.exists(os.path.join(self.out, ".meta-stats.test.ecriture.json")))
        self.assertTrue(any("incomplète" in p for p in RD.verify_publication(self.out, "test")))
        with self.assertRaises(RD.ReadRefused):
            RD.lire("coach", os.path.join(self.out, "meta-stats.test.json"), dataset="test")
        with mock.patch.object(O, "_b5_relecture", side_effect=RuntimeError("relecture impossible")):
            with self.assertRaises(RuntimeError):                          # reprise sans relecture : rien de validé
                O.recover(self.out, "test")
        self.assertTrue(os.path.exists(os.path.join(self.out, ".meta-stats.test.ecriture.json")))
        self.assertEqual(O.recover(self.out, "test")["etat"], "terminee")    # relecture rétablie : vérifiée
        self.assertEqual(RD.verify_publication(self.out, "test"), [])

    def test_b5_signale_un_probleme_fichiers_retires(self):
        with mock.patch.object(O, "_b5_relecture", return_value=["incohérence simulée"]):
            with self.assertRaises(O.OutputRefused) as cm:
                self.write()
        self.assertIn("B5 : incohérence simulée", str(cm.exception))
        self.assertEqual(os.listdir(self.out), [])

    def test_fichier_manquant(self):
        self.write()
        os.remove(os.path.join(self.out, "meta-stats-expert.test.json"))
        self.assertTrue(any("absent" in p for p in RD.verify_publication(self.out, "test")))


if __name__ == "__main__":
    unittest.main()
