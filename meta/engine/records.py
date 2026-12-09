"""Opérations élémentaires sur les enregistrements, partagées par l'import, les fusions et l'annulation."""
import hashlib

from .store import dumps


def active(recs):
    return [r for r in recs if r.get("status", "active") == "active"]


def rec_hash(rec):
    """Empreinte du contenu d'un enregistrement, hors historique (l'historique ne fait que
    s'allonger ; ce qui compte pour l'annulation est le contenu des données)."""
    rec = {k: v for k, v in rec.items() if k != "history"}
    return hashlib.sha1(dumps(rec).encode()).hexdigest()


def find_match(store, tournament_id, phase, rnd, ea, eb, exclude=None):
    """Match actif identique : même tournoi, même phase, même ronde, mêmes participations."""
    for m in active(store.all("matches")):
        if (m["id"] != exclude and m["tournament_id"] == tournament_id and m.get("phase") == phase
                and m.get("round") == rnd and m["entry_a"] == ea and m["entry_b"] == eb):
            return m
    return None


def canonical_pair(ea, eb, winner, games):
    """Range les deux participations dans l'ordre des identifiants (inverse winner et manches si besoin)."""
    if eb is not None and eb < ea:
        ea, eb = eb, ea
        winner = {"a": "b", "b": "a"}.get(winner, winner)
        if games:
            games = {"a": games["b"], "b": games["a"], "draws": games["draws"]}
    return ea, eb, winner, games


def merge_match_into(dup, outcome, winner, games, sources, conflicts, origin):
    """Réunit un match entrant avec un match identique existant. Retourne "conflict" ou None.
    - même résultat, mêmes manches ou manches absentes : réunis (score absent complété) ;
    - même résultat, manches différentes : conflit match.games, score existant conservé ;
    - résultat existant inconnu : complété ; résultat entrant inconnu : ignoré ;
    - nul existant « non précisé » et nul entrant précisé (joué ou volontaire) : complété ;
      nul entrant « non précisé » face à un nul précisé : ignoré (étape 0) ;
    - résultats contradictoires (dont nul joué contre nul volontaire) : conflit match.result,
      résultat existant conservé, jamais tranché automatiquement.
    Les sources sont toujours cumulées."""
    dup["sources"].extend(s for s in sources if s not in dup["sources"])
    if (dup["outcome"], dup["winner"]) == (outcome, winner):
        if games is None or dup.get("games") == games:
            return None
        if dup.get("games") is None:
            dup["games"] = games
            return None
        conflicts.append({"field": "match.games", "match": dup["id"], "origin": origin,
                          "kept": dup["games"], "incoming": games})
        return "conflict"
    if dup["outcome"] == "unknown":
        dup.update(outcome=outcome, winner=winner, games=games)
        return None
    if outcome == "unknown":
        return None
    if dup["winner"] == "draw" and winner == "draw" and "draw_unspecified" in (dup["outcome"], outcome):
        # un nul « non précisé » est complété par le type de nul qu'une autre source précise
        if dup["outcome"] == "draw_unspecified":
            dup["outcome"] = outcome
        if games is None or dup.get("games") == games:
            return None
        if dup.get("games") is None:
            dup["games"] = games
            return None
        conflicts.append({"field": "match.games", "match": dup["id"], "origin": origin,
                          "kept": dup["games"], "incoming": games})
        return "conflict"
    conflicts.append({"field": "match.result", "match": dup["id"], "origin": origin,
                      "kept": {"outcome": dup["outcome"], "winner": dup["winner"], "games": dup.get("games")},
                      "incoming": {"outcome": outcome, "winner": winner, "games": games}})
    return "conflict"
