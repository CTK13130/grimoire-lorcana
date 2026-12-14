"""Jeu de démonstration FICTIF du palier C (étape 1, tâche C4).

build(root, dataset="test") crée un dossier de données neuf dans `root` (un dossier temporaire,
jamais meta/db ; pour « real », seulement le faux meta/db des tests, FakeRealDb) et l'enregistre.
Tout y est inventé : tournois, joueurs, dates, périodes.

Contenu voulu, pour que chaque exclusion apparaisse avec son motif :
  - Core et Infinity ; BO3 (Tournoi des Lanternes) et BO1 avec un Top Cut en BO3 (Coupe Suisse) ;
  - une contestation entre sources (résultat d'un match) : la seconde saisie du même tournoi est
    fusionnée automatiquement ; ses participations et son match sont « absorbés par une fusion »
    (motifs inactive et tournament_not_active, plus entry_excluded pour le match) ;
  - une demande en attente : un tournoi à valider, avec ses participations et ses matchs (motif
    tournament_not_active seul, tournoi au statut pending_review) ;
  - un import rejeté (import erroné, définitif) ;
  - une période inconnue : en Core sous le seuil de 10 % (exclusion seule), en Infinity au-delà
    (format refusé, motif periode_inconnue) ;
  - une participation sans pseudonyme ; une liste incomplète (carte inconnue) ; une liste non
    conforme ; des participations sans liste ;
  - des matchs non joués (abandon, exemption) et un nul joué.
"""
import os
import shutil

from meta.engine.dataset import MARKER, read_marker, write_marker
from meta.engine.importer import run_import
from meta.engine.review import reject_tournament
from meta.engine.store import Store
from meta.engine.tests import helpers as H

# 56 cartes : une liste non conforme (moins de 60 cartes)
DECK_SHORT = "\n".join(H.DECK_FR.splitlines()[:-1])
# Cas d'exclusion attendus : (unité, statut du tournoi ou None, motifs exacts de chaque enregistrement
# du cas). Un même enregistrement peut porter plusieurs motifs (population.REASONS).
EXPECTED = {
    "demande en attente": ("entries", "pending_review", ("tournament_not_active",)),
    "absorbé par une fusion": ("entries", "merged", ("inactive", "tournament_not_active")),
    "import rejeté": ("entries", "rejected", ("tournament_rejected",)),
    "période inconnue": ("entries", "active", ("no_period",)),
    "match d'une demande en attente": ("matches", "pending_review", ("tournament_not_active", "entry_excluded")),
    "match non joué d'une demande en attente": ("matches", "pending_review",
                                                ("tournament_not_active", "not_played", "entry_excluded")),
    "match absorbé par une fusion": ("matches", "merged", ("inactive", "tournament_not_active", "entry_excluded")),
    "contestation": ("matches", "active", ("contested",)),
    "match non joué (abandon, exemption)": ("matches", "active", ("not_played",)),
    "sans liste": ("lists", None, ("no_deck",)),
    "liste incomplète": ("lists", None, ("deck_incomplete",)),
    "liste non conforme": ("lists", None, ("deck_not_conform",)),
}
EXPECTED_REFUSED_FORMATS = {"infinity": "periode_inconnue"}


def cases(store, policy=None):
    """{cas: nombre d'enregistrements} : chaque enregistrement écarté rangé dans le cas dont les
    motifs exacts et le statut du tournoi correspondent ; « autre » sinon. Un enregistrement n'est
    rangé qu'une fois."""
    from meta.engine.population import population
    pop = population(store, policy, dataset=store.dataset)
    out = {k: 0 for k in EXPECTED}
    out["autre"] = 0
    for unit in ("entries", "matches"):
        for rid, st in pop[unit].items():
            rec = store.get(unit, rid)
            tstat = (store.get("tournaments", rec["tournament_id"]) or {}).get("status")
            if unit == "entries" and st["counted"]:
                reasons, u, ts = tuple(st["deck_reasons"]), "lists", None
                if not reasons:
                    continue
            elif st["counted"]:
                continue
            else:
                reasons, u, ts = tuple(st["reasons"]), unit, tstat
            hit = [k for k, (eu, es, er) in EXPECTED.items() if eu == u and es == ts and set(er) == set(reasons)]
            out[hit[0] if hit else "autre"] += 1
    return out


def players(n, prefix, deck=None):
    return [dict({"player": f"{prefix} {i:02d}", "rank": i}, **({"deck": deck} if deck else {}))
            for i in range(1, n + 1)]


def build(root, dataset="test", index=None):
    """Dossier de démonstration enregistré dans root ; rend le Store."""
    os.environ.setdefault("META_PSEUDO_KEY", H.KEY)
    index = index or H.card_index()
    os.makedirs(root, exist_ok=True)
    if not set(os.listdir(root)) <= {"sources.jsonl", MARKER}:
        raise ValueError(f"{root} n'est pas vide")
    shutil.copy(os.path.join(H.ROOT, "meta", "db", "sources.jsonl"), root)
    if os.path.exists(os.path.join(root, MARKER)):          # faux meta/db des tests (FakeRealDb)
        ds, why = read_marker(root)
        if ds != dataset:
            raise ValueError(f"marqueur « {ds} » au lieu de « {dataset} » ({why})")
    else:
        write_marker(root, dataset)
    s = Store(root)
    for p in H.TEST_PERIODS:
        s.put("periods", dict(p))

    def imp(name, date, entries, matches=(), structure=None, fmt="core", anonymous=False, collected="2026-12-08",
            **over):
        t = {"name": name, "date": date, "format": fmt, "organizer": f"Org {name}", "players": None,
             "structure": structure or {"rounds": 6, "best_of": 3, "top_cut": 0}}
        d = H.doc(dataset=dataset, collected_at=collected, tournament=t, entries=list(entries), matches=list(matches),
                  **over)
        return run_import(s, index, d, anonymous=anonymous, now="2026-12-09")

    # Core, BO3 : tournoi de base (liste incomplète, abandon, nul joué, exemption)
    run_import(s, index, H.doc(dataset=dataset), now="2026-12-09")
    # contestation : une seconde saisie donne un autre résultat pour le match Alice–Bob
    run_import(s, index, H.doc(dataset=dataset, collected_at="2026-12-10", entries=[],
                                matches=[{"round": 1, "a": "Alice Martin", "b": "Bob", "result": "loss"}]),
               now="2026-12-10")
    # Core, BO1 avec Top Cut en BO3 ; listes conformes, une non conforme, des participations sans liste
    entries = players(6, "Suisse", H.DECK_FR) + [{"player": "Suisse 07", "rank": 7, "deck": DECK_SHORT}] \
        + players(14, "SansListe")[6:]
    matches = [{"round": 1, "a": "Suisse 01", "b": "Suisse 02", "result": "win", "games": [1, 0]},
               {"round": 1, "a": "Suisse 03", "b": "Suisse 04", "result": "win", "games": [1, 0]},
               {"round": 2, "a": "Suisse 01", "b": "Suisse 03", "result": "loss", "games": [0, 1]},
               {"round": 1, "phase": "top", "a": "Suisse 01", "b": "Suisse 05", "result": "win", "games": [2, 1]}]
    imp("Coupe Suisse", "2026-11-14", entries, matches,
        structure={"rounds": 5, "best_of": 1, "best_of_top": 3, "top_cut": 4})
    # Core : participations sans pseudonyme
    imp("Coupe Anonyme", "2026-11-21", [{"rank": 1}, {"rank": 2}], anonymous=True)
    # Core : période inconnue (avant la première période fictive), sous le seuil de 10 %
    imp("Coupe Ancienne", "2019-06-01", [{"player": "Ancien 01", "rank": 1}])
    # Core : import rejeté
    bad = imp("Import Errone", "2026-11-03", players(3, "Errone"))
    reject_tournament(s, bad["tournament_id"], by="demo", reason="import erroné (démonstration)")
    # Core : demande en attente (même tournoi, autre date) avec ses participations et ses matchs
    base = H.doc(dataset=dataset)
    run_import(s, index, H.doc(dataset=dataset, collected_at="2026-12-10",
                               tournament=dict(base["tournament"], date="2026-12-09")), now="2026-12-10")
    # Infinity : période inconnue au-delà de 10 % : format refusé
    imp("Coupe Infinie", "2026-11-07", players(4, "Infini"), fmt="infinity")
    imp("Coupe Infinie Ancienne", "2019-05-04", players(2, "Infini Ancien"), fmt="infinity")
    s.save()
    return s
