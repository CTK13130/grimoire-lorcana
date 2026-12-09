import copy
import json
import os
import shutil
import tempfile

from meta.engine.cards import CardIndex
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


def new_store(tmp):
    db = os.path.join(tmp, "db")
    os.makedirs(db)
    shutil.copy(os.path.join(ROOT, "meta", "db", "sources.jsonl"), db)
    s = Store(db)
    s.put("sources", {"id": "test-api", "name": "API de test", "kind": "api", "tos_status": "allowed",
                      "tos_checked_at": "2026-12-01", "tos_url": "https://example.test/tos", "tos_notes": None,
                      "attribution": None, "url": "https://example.test"})
    return s


def doc(**over):
    d = {
        "schema": "lme-import/1", "source_id": "ctk-manual", "source_ref": None, "collected_at": "2026-12-08",
        "tournament": {"name": "Tournoi des Lanternes", "date": "2026-12-06", "format": "core", "country": "FR",
                       "organizer": "Boutique Test", "players": 16, "structure": {"rounds": 4, "best_of": 3, "top_cut": 4}},
        "entries": [
            {"player": "Alice Martin", "rank": 1, "record": "4-0", "deck": DECK_FR},
            {"player": "Bob", "rank": 2, "record": [3, 1, 0], "deck": DECK_FR},
            {"player": "Chloé", "rank": 3, "record": "2-1-1", "deck": "4 Lanterne\n2 Carte Qui N'Existe Pas"},
        ],
        "matches": [
            {"round": 1, "a": "Alice Martin", "b": "Bob", "result": "win", "games": [2, 1]},
            {"round": 2, "a": "Bob", "b": "Chloé", "result": "win", "reason": "abandon"},
            {"round": 3, "a": "Chloé", "b": "Alice Martin", "result": "draw"},
            {"round": 4, "a": "Alice Martin", "result": "bye"},
        ],
    }
    for k, v in over.items():
        if k == "tournament":
            d["tournament"] = dict(d["tournament"], **v)
        else:
            d[k] = v
    return copy.deepcopy(d)


class TmpMixin:
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["META_PSEUDO_KEY"] = KEY
        self.store = new_store(self.tmp)
        self.index = card_index()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def db_text(self):
        self.store.save()
        out = ""
        for f in sorted(os.listdir(self.store.root)):
            with open(os.path.join(self.store.root, f), encoding="utf-8") as fh:
                out += fh.read()
        return out
