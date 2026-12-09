"""Modèle des résultats de matchs.

Un match est stocké avec deux champs normalisés :
  outcome : played (joué jusqu'au bout) | concession (abandon) | forfeit (forfait / absence)
            | bye (exempt) | unknown (résultat inconnu)
  winner  : "a" | "b" | "draw" | null

Correspondance avec les résultats demandés :
  victoire  -> played,     winner = vainqueur
  défaite   -> played,     winner = adversaire
  égalité   -> played,     winner = draw
  abandon   -> concession, winner = celui qui n'a pas abandonné
  forfait   -> forfeit,    winner = celui qui n'a pas déclaré forfait
  inconnu   -> unknown,    winner = null
  exempt    -> bye,        winner = a, sans adversaire

Format d'entrée (point de vue du joueur A) :
  {"round": 3, "a": "Pseudo", "b": "Autre", "result": "win|loss|draw|unknown|bye",
   "reason": "played|abandon|forfeit" (facultatif), "games": [2, 1, 0] (facultatif, A-B-nuls)}
  « reason » s'applique au perdant : result=loss + reason=abandon => A a abandonné.

Identité d'un match : tournoi + phase (swiss | top) + ronde + paire de participations.
Deux matchs de phases différentes ne sont jamais fusionnés, même ronde et mêmes joueurs.

Pour les analyses (étape 2) : seuls les matchs « played » comptent dans les taux de victoire
et les matchups ; abandons, forfaits, exemptions et inconnus sont comptés à part.
"""

RESULTS = {"win", "loss", "draw", "unknown", "bye"}
PHASES = {"swiss", "top"}   # rondes suisses / phase finale (Top Cut)
REASONS = {"played", "abandon", "forfeit"}
OUTCOMES = {"played", "concession", "forfeit", "bye", "unknown"}


class MatchError(ValueError):
    pass


def normalize(result, reason=None, has_b=True):
    result = (result or "unknown").lower()
    reason = (reason or "played").lower()
    if result not in RESULTS:
        raise MatchError(f"résultat invalide : {result}")
    if reason not in REASONS:
        raise MatchError(f"motif invalide : {reason}")
    if result == "bye":
        if has_b:
            raise MatchError("exemption avec un adversaire")
        return "bye", "a"
    if not has_b:
        raise MatchError("match sans adversaire qui n'est pas une exemption")
    if result == "unknown":
        return "unknown", None
    if result == "draw":
        if reason != "played":
            raise MatchError("une égalité ne peut pas être un abandon ou un forfait")
        return "played", "draw"
    winner = "a" if result == "win" else "b"
    outcome = {"played": "played", "abandon": "concession", "forfeit": "forfeit"}[reason]
    return outcome, winner


def validate_games(games, winner, outcome):
    if games is None:
        return None
    if not (isinstance(games, (list, tuple)) and len(games) in (2, 3) and all(isinstance(x, int) and x >= 0 for x in games)):
        raise MatchError(f"détail des manches invalide : {games}")
    a, b = games[0], games[1]
    d = games[2] if len(games) == 3 else 0
    if outcome == "played":
        if winner == "a" and not a > b or winner == "b" and not b > a or winner == "draw" and a != b:
            raise MatchError(f"manches {games} incohérentes avec le résultat")
    return {"a": a, "b": b, "draws": d}
