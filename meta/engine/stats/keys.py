"""Clés d'identification communes (étape 1, T1.1).

Tous les modules identifient tournois, personnes, listes, archétypes et matchs par les clés de
ce seul module. Aucune clé ne contient de nom de joueur : seulement des identifiants internes et
des pseudonymes HMAC.

Personne (cahier, « Population analysable ») :
  - pseudonyme résolu par les équivalences ACTIVES (identity_links) : deux pseudonymes liés sont
    une seule personne ; une équivalence révoquée ne lie plus rien ;
  - participation sans pseudonyme : personne distincte, propre à cette participation
    (clé « sans_pseudonyme:<id de participation> »), marquée `anonymous` pour que l'indicateur
    le mentionne (règle des 10 %, palier B).
Liste : empreinte exacte (decklist_id, cartes et impressions) et empreinte fonctionnelle
  (réimpressions regroupées par ckey) ; None si aucune liste n'est enregistrée.
Archétype : version des définitions + identifiant. Tant qu'aucune version de définitions n'existe
  (étape 1), toute participation est « non_classe » avec la version « aucune ». « non_classe »
  n'est jamais un archétype (refus obligatoire du cahier).
Tournoi et match : leurs identifiants internes, tels qu'enregistrés.
"""
from .. import identities

NO_DEFINITIONS = "aucune"
UNCLASSIFIED = "non_classe"
ANONYMOUS_PREFIX = "sans_pseudonyme:"


class KeyError_(ValueError):
    pass


class PersonKeys:
    """Clés de personne d'un dossier, calculées une fois (équivalences actives lues à la création)."""

    def __init__(self, store):
        self._canonical = identities.resolver(store)

    def of_entry(self, entry):
        """(clé, anonyme) pour une participation."""
        pid = entry.get("player_id")
        if pid:
            return self._canonical(pid), False
        return ANONYMOUS_PREFIX + entry["id"], True


def deck_key(store, entry):
    """{"exact", "functional"} ou None si la participation n'a pas de liste enregistrée."""
    did = entry.get("decklist_id")
    if not did:
        return None
    d = store.get("decklists", did)
    if d is None:
        raise KeyError_(f"{entry['id']} : liste {did} introuvable")
    return {"exact": did, "functional": d.get("functional_fingerprint")}


def archetype_key(entry, definitions_version=NO_DEFINITIONS):
    """{"definitions_version", "archetype"}. Étape 1 : aucune version de définitions, donc
    toujours non classé (l'archetype_id éventuel d'une participation n'est pas lu sans version)."""
    if definitions_version == NO_DEFINITIONS:
        return {"definitions_version": NO_DEFINITIONS, "archetype": UNCLASSIFIED}
    raise KeyError_("aucune version de définitions d'archétypes n'existe à l'étape 1")


def is_archetype(key):
    """Vrai seulement pour un archétype classé : « non_classe » n'en est jamais un."""
    return bool(key) and key.get("archetype") not in (None, UNCLASSIFIED) \
        and key.get("definitions_version") not in (None, NO_DEFINITIONS)


def tournament_key(record):
    """Tournoi d'un tournoi, d'une participation ou d'un match."""
    return record["id"] if "tournament_id" not in record else record["tournament_id"]


def match_key(match):
    return match["id"]
