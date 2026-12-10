import copy
import hashlib
import json
import os
import shutil
import tempfile
from unittest import mock

from meta.engine import dataset as D
from meta.engine.cards import CardIndex
from meta.engine.dataset import write_marker
from meta.engine.store import Store

HERE = os.path.dirname(__file__)
FIX = os.path.join(HERE, "fixtures")
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
KEY = "cle-de-test-0123456789abcdef"

# 32 cartes Ambre + 28 cartes Émeraude = 60 cartes (noms français de la base)
DECK_FR = "\n".join([
    "# Ambre", "4 Ariel - Sur des jambes humaines", "4x Ariel - Chanteuse exceptionnelle",
    "4 Cendrillon - Douce et charmante", "Dingo - Mousquetaire x4", "4 Hadès - Roi de l'Olympe",
    "4 Hadès - Seigneur des Enfers", "4 × Heihei - Picoreur de bateau", "4 Le Fou - Empoté",
    "Personnages (28)", "4 Aladdin - Prince Ali", "4 La Bête - Fléau des loups",
    "4 Chat du Cheshire - N'a pas toujours toute sa tête", "4 Cruella d'Enfer - Cruelle Diablesse",
    "4 Le Duc de Weselton - Dignitaire opportuniste", "4 Flynn Rider - Charmant voleur", "4 Génie - Fait le show",
])


def card_index(with_en=True):
    return CardIndex.load(os.path.join(FIX, "cards.json"), os.path.join(FIX, "en_cards.json") if with_en else None)


# Périodes FICTIVES, propres aux tests (jeu « test ») : elles ne décrivent aucune vraie sortie de
# chapitre et ne sont jamais copiées dans meta/db.
TEST_PERIODS = [
    {"id": "test-core-p1", "format": "core", "start": "2020-01-01", "kind": "other", "label": "Période fictive de test",
     "source_url": "https://example.test/periodes", "source_checked_at": "2026-12-01", "checked_by": "tests", "note": None},
    {"id": "test-infinity-p1", "format": "infinity", "start": "2020-01-01", "kind": "other",
     "label": "Période fictive de test", "source_url": "https://example.test/periodes",
     "source_checked_at": "2026-12-01", "checked_by": "tests", "note": None},
    # limites de vérification FICTIVES : couvrent les dates des tournois de test
    {"id": "test-core-verif", "format": "core", "kind": "coverage", "verified_until": "2026-12-09",
     "source_url": "https://example.test/periodes", "source_checked_at": "2026-12-09", "checked_by": "tests", "note": None},
    {"id": "test-infinity-verif", "format": "infinity", "kind": "coverage", "verified_until": "2026-12-09",
     "source_url": "https://example.test/periodes", "source_checked_at": "2026-12-09", "checked_by": "tests", "note": None},
]


def new_store(tmp, dataset="test", periods=True):
    """Dossier de données temporaire, déclaré « test » (jamais meta/db)."""
    db = os.path.join(tmp, "db")
    os.makedirs(db)
    shutil.copy(os.path.join(ROOT, "meta", "db", "sources.jsonl"), db)
    write_marker(db, dataset)
    s = Store(db)
    if periods:
        for p in TEST_PERIODS:
            s.put("periods", dict(p))
    s.put("sources", {"id": "test-api", "name": "API de test", "kind": "api", "tos_status": "allowed",
                      "tos_checked_at": "2026-12-01", "tos_url": "https://example.test/tos", "tos_notes": None,
                      "attribution": None, "url": "https://example.test"})
    return s


def doc(**over):
    d = {
        "schema": "lme-import/2", "dataset": "test", "draws_distinguished": True,
        "source_id": "ctk-manual", "source_ref": None, "collected_at": "2026-12-08",
        "tournament": {"name": "Tournoi des Lanternes", "date": "2026-12-06", "format": "core", "country": "FR",
                       "organizer": "Boutique Test", "players": 16, "structure": {"rounds": 6, "best_of": 3, "top_cut": 4}},
        "entries": [
            {"player": "Alice Martin", "rank": 1, "record": "4-0", "deck": DECK_FR},
            {"player": "Bob", "rank": 2, "record": [3, 1, 0], "deck": DECK_FR},
            {"player": "Chloé", "rank": 3, "record": "2-1-1", "deck": "4 Lanterne\n2 Carte Qui N'Existe Pas"},
        ],
        "matches": [
            {"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "games": [2, 1]},
            {"round": 2, "a": "Bob", "b": "Chloé", "result": "win", "reason": "abandon"},
            {"round": 3, "a": "Chloé", "b": "Alice Martin", "result": "draw", "reason": "played"},
            {"round": 4, "a": "Alice Martin", "result": "bye"},
        ],
    }
    for k, v in over.items():
        if k == "tournament":
            d["tournament"] = dict(d["tournament"], **v)
        else:
            d[k] = v
    return copy.deepcopy(d)


REAL_DB_DIR = os.path.join(ROOT, "meta", "db")


def real_db_fingerprint():
    """Empreinte du vrai meta/db (noms et contenus de tous ses fichiers), pour vérifier qu'aucun
    test ne l'a modifié. Le vrai meta/db n'est jamais qu'en lecture dans les tests."""
    h = hashlib.sha256()
    for dp, dn, fn in os.walk(REAL_DB_DIR):
        dn.sort()
        for f in sorted(fn):
            if f.endswith(".pyc"):
                continue
            path = os.path.join(dp, f)
            h.update(os.path.relpath(path, REAL_DB_DIR).encode() + b"\0")
            with open(path, "rb") as fh:
                h.update(fh.read())
    return h.hexdigest()


class FakeRealDb:
    """Dossier temporaire qui joue le rôle de meta/db (dataset.DB_DIR et dataset.REAL_DB redirigés).
    Les tests de refus visent ce dossier, jamais le vrai meta/db."""
    def __init__(self, tmp, with_marker=True):
        self.path = os.path.realpath(os.path.join(tmp, "faux-meta-db"))
        self.with_marker = with_marker
        self._patches = [mock.patch.object(D, "DB_DIR", self.path), mock.patch.object(D, "REAL_DB", self.path)]

    def __enter__(self):
        for p in self._patches:
            p.start()
        os.makedirs(self.path, exist_ok=True)
        shutil.copy(os.path.join(REAL_DB_DIR, "sources.jsonl"), self.path)
        if self.with_marker:
            write_marker(self.path, "real")
        return self

    def __exit__(self, *exc):
        for p in reversed(self._patches):
            p.stop()
        return False


class TmpMixin:
    def setUp(self):
        self._real_db_before = real_db_fingerprint()
        self.tmp = tempfile.mkdtemp()
        os.environ["META_PSEUDO_KEY"] = KEY
        self.store = new_store(self.tmp)
        self.index = card_index()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.assertEqual(real_db_fingerprint(), self._real_db_before, "le vrai meta/db a été modifié par un test")

    def db_text(self):
        self.store.save()
        out = ""
        for f in sorted(os.listdir(self.store.root)):
            with open(os.path.join(self.store.root, f), encoding="utf-8") as fh:
                out += fh.read()
        return out
