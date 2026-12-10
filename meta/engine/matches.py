"""Modèle des résultats de matchs.

Un match est stocké avec deux champs normalisés :
  outcome : played (joué jusqu'au bout) | concession (abandon) | forfeit (forfait / absence)
            | bye (exempt) | unknown (résultat inconnu)
            | intentional_draw (nul volontaire) | draw_unspecified (nul dont la source ne précise
              pas s'il est joué ou volontaire) | penalty (match perdu sur pénalité signalée)
  winner  : "a" | "b" | "draw" | null

Correspondance avec les résultats demandés (format lme-import/2) :
  victoire                  -> played,           winner = vainqueur
  défaite                   -> played,           winner = adversaire
  nul joué                  -> played,           winner = draw   (reason = played)
  nul volontaire            -> intentional_draw, winner = draw   (reason = intentional)
  nul non précisé           -> draw_unspecified, winner = draw   (source qui ne distingue pas)
  abandon                   -> concession,       winner = celui qui n'a pas abandonné
  forfait                   -> forfeit,          winner = celui qui n'a pas déclaré forfait
  pénalité                  -> penalty,          winner = celui qui n'a pas été pénalisé
  inconnu                   -> unknown,          winner = null
  exempt                    -> bye,              winner = a, sans adversaire

Format d'entrée (point de vue du joueur A) :
  {"round": 3, "a": "Pseudo", "b": "Autre", "result": "win|loss|draw|unknown|bye",
   "reason": "played|abandon|forfeit|penalty|intentional" (facultatif), "games": [2, 1, 0] (facultatif, A-B-nuls)}
  « reason » s'applique au perdant : result=loss + reason=abandon => A a abandonné.
  Pour un nul : si la source distingue les nuls (draws_distinguished = true), reason vaut
  obligatoirement played ou intentional ; sinon reason est interdit et le nul est « non précisé ».
  Rien n'est deviné.

Identité d'un match : tournoi + phase (swiss | top) + ronde + paire de participations.
Deux matchs de phases différentes ne sont jamais fusionnés, même ronde et mêmes joueurs.

Pour les analyses : seuls les matchs « played » sont comptés ; les nuls joués sont marqués pour
être publiés à part ; nuls volontaires, nuls non précisés, pénalités, abandons, forfaits,
exemptions et inconnus sont écartés avec leur motif.

Manches selon le nombre de manches du tournoi (best_of) : en BO1, au plus une manche au total ;
en BO3, au plus deux manches gagnées par joueur, et jamais 2-2 (le match s'arrête dès deux
manches gagnées). Rien d'autre n'est supposé (1-0 au temps reste admis).
"""

RESULTS = {"win", "loss", "draw", "unknown", "bye"}
PHASES = {"swiss", "top"}   # rondes suisses / phase finale (Top Cut)
REASONS = {"played", "abandon", "forfeit", "penalty", "intentional"}
OUTCOMES = {"played", "concession", "forfeit", "bye", "unknown", "intentional_draw", "draw_unspecified", "penalty"}
DRAW_OUTCOMES = {"played", "intentional_draw", "draw_unspecified"}   # issues possibles quand winner = draw
BEST_OF = (1, 3)


class MatchError(ValueError):
    pass


def normalize(result, reason=None, has_b=True, draws_distinguished=True):
    result = (result or "unknown").lower()
    if reason is not None:
        if not isinstance(reason, str):
            raise MatchError(f"motif invalide : {reason!r}")
        reason = reason.lower()
        if reason not in REASONS:
            raise MatchError(f"motif invalide : {reason}")
    if result not in RESULTS:
        raise MatchError(f"résultat invalide : {result}")
    if result == "bye":
        if has_b:
            raise MatchError("exemption avec un adversaire")
        if reason not in (None, "played"):
            raise MatchError(f"une exemption ne peut pas avoir le motif {reason}")
        return "bye", "a"
    if not has_b:
        raise MatchError("match sans adversaire qui n'est pas une exemption")
    if result == "unknown":
        if reason not in (None, "played"):
            raise MatchError(f"un résultat inconnu ne peut pas avoir le motif {reason}")
        return "unknown", None
    if result == "draw":
        if not draws_distinguished:
            if reason is not None:
                raise MatchError("la source ne distingue pas nul joué et nul volontaire : reason interdit pour un nul")
            return "draw_unspecified", "draw"
        if reason == "played":
            return "played", "draw"
        if reason == "intentional":
            return "intentional_draw", "draw"
        if reason is None:
            raise MatchError("nul : préciser reason = played ou intentional (la source distingue les nuls)")
        raise MatchError(f"une égalité ne peut pas avoir le motif {reason}")
    if reason == "intentional":
        raise MatchError("le motif intentional ne s'applique qu'à un nul")
    winner = "a" if result == "win" else "b"
    outcome = {"played": "played", "abandon": "concession", "forfeit": "forfeit",
               "penalty": "penalty"}[reason or "played"]
    return outcome, winner


def validate_games(games, winner, outcome, best_of=None):
    if games is None:
        return None
    if not (isinstance(games, (list, tuple)) and len(games) in (2, 3)
            and all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in games)):
        raise MatchError(f"détail des manches invalide : {games}")
    a, b = games[0], games[1]
    d = games[2] if len(games) == 3 else 0
    if outcome == "played":
        if winner == "a" and not a > b or winner == "b" and not b > a or winner == "draw" and a != b:
            raise MatchError(f"manches {games} incohérentes avec le résultat")
    elif winner == "draw" and a != b:
        raise MatchError(f"manches {games} incohérentes avec un nul")
    if best_of == 1 and a + b + d > 1:
        raise MatchError(f"manches {games} impossibles en BO1 (une seule manche)")
    if best_of == 3 and (a > 2 or b > 2):
        raise MatchError(f"manches {games} impossibles en BO3 (au plus deux manches gagnées)")
    if best_of == 3 and a == 2 and b == 2:
        raise MatchError(f"manches {games} impossibles en BO3 (le match s'arrête dès deux manches gagnées)")
    return {"a": a, "b": b, "draws": d}
