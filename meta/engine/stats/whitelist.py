"""Listes blanches du Coach et de Meta Evolution (étape 1, palier B, tâche B7).

Cahier rev 84, « Alimentation du Coach > Listes blanches » : le Coach et Meta Evolution ne lisent
que meta-stats.json, et seulement les identifiants de leur liste ; tout le reste est refusé, même
publiable. Jamais sur une liste blanche : perf.card_association (C7), comparaisons de variantes,
matchup.estimated, espérance modélisée, résultats du Top Cut, séries à l'intérieur d'une
période, taux en manches, tout indicateur anecdotique.

Une lecture est autorisée seulement si (A3, P2) :
  - l'identifiant est sur la liste du lecteur et pas sur la liste « jamais » ;
  - l'indicateur est publiable de niveau faible à bonne (un anecdotique, un exploratoire ou un
    refus ne passe jamais) ;
  - la condition attachée est remplie : matchup.ev_observed « u ≤ 0,10 », déjà assurée par son
    statut publiable (ligne 20, encore en attente : aujourd'hui toujours refusé) ;
  - pour perf.wr, « toujours avec perf.pilot_level » (cahier : liste blanche du Coach ; « Niveau des
    pilotes » : « Il est toujours affiché avec le taux… ne sert jamais à corriger le taux » ;
    Coach : « Le niveau des pilotes est toujours cité avec le taux » ; test d'échec : « un taux
    cité sans le niveau des pilotes » ; grille, ligne 2 : « Diagnostic, toujours affiché avec le
    taux de A »).

perf.pilot_level n'est PAS un indicateur autorisé du Coach : il n'est pas sur sa liste et
access("coach", perf.pilot_level) reste refusé (hors_liste_blanche). C'est une information
complémentaire obligatoire de perf.wr : select() la rattache au perf.wr retenu (même sujet,
même périmètre, publiable de niveau faible à bonne) dans « complements », jamais dans
« autorises ». Un perf.wr sans complément lisible est refusé (complement_obligatoire_absent) ;
un perf.pilot_level sans perf.wr retenu n'est jamais transmis.
Inaccessibles pour l'instant, mais inscrits : deck.core et evo.emergence (sans ligne de grille),
perf.compare et evo.delta (méthode non disponible, A8), evo.slope (exploratoire). Chaque lecture
refusée porte son motif. L'intégration du Coach dans l'appli (Deck → Coach) n'est pas faite ici.
"""
from . import registry as R
from .indicator import base_id

READERS = ("coach", "meta_evolution")
PUBLIC_LEVELS = ("faible", "moyenne", "bonne")


def _readable(indicator, reg):
    """(lisible, motif) indépendamment de la liste du lecteur : statut et niveau."""
    st = indicator["status"]
    if st == "refus":
        return False, indicator["refusal"]["code"]
    if st == "exploratoire":
        return False, "exploratoire"
    level = (indicator.get("reliability") or {}).get("level")
    if level in reg.never_levels:
        return False, "anecdotique"
    if level not in PUBLIC_LEVELS:
        return False, "niveau_non_publiable"
    return True, None


def access(reader, indicator, registry=None):
    """(autorisé, motif) pour un indicateur final."""
    reg = registry or R.load()
    if reader not in READERS:
        raise ValueError(f"lecteur inconnu : {reader!r}")
    b = base_id(indicator["id"])
    if b in reg.never_ids:
        return False, "liste_jamais"
    if b not in reg.whitelists[reader]:
        return False, "hors_liste_blanche"
    return _readable(indicator, reg)


def _subject_key(ind):
    """Même sujet (suffixe de l'identifiant après l'identifiant de base) et même périmètre."""
    return (ind["id"][len(base_id(ind["id"])):], tuple(sorted((ind.get("scope") or {}).items())))


COMPLEMENTS = {"coach": {"perf.wr": "perf.pilot_level"}, "meta_evolution": {}}


def select(reader, indicators, registry=None):
    """{"autorises": [indicateurs de la liste du lecteur],
        "complements": {id d'un autorisé: indicateur complémentaire obligatoire},
        "refus": [(id, motif)]}.
    Un complément n'est jamais un autorisé : il ne voyage qu'attaché à l'indicateur qu'il accompagne."""
    reg = registry or R.load()
    if reader not in READERS:
        raise ValueError(f"lecteur inconnu : {reader!r}")
    need = COMPLEMENTS[reader]
    if need and not all(reg.conditions[reader].get(k) for k in need):
        raise R.RegistryError("complément obligatoire sans condition correspondante au registre")
    comps = {}
    for i in indicators:
        if base_id(i["id"]) in need.values() and _readable(i, reg)[0]:
            comps.setdefault((base_id(i["id"]), _subject_key(i)), i)
    out = {"autorises": [], "complements": {}, "refus": []}
    for ind in indicators:
        a, why = access(reader, ind, reg)
        if not a:
            out["refus"].append((ind["id"], why))
            continue
        cb = need.get(base_id(ind["id"]))
        if cb:
            c = comps.get((cb, _subject_key(ind)))
            if c is None:
                out["refus"].append((ind["id"], "complement_obligatoire_absent"))
                continue
            out["complements"][ind["id"]] = c
        out["autorises"].append(ind)
    return out
