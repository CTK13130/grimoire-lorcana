"""Pseudonymisation des joueurs.

- Le nom du joueur n'est jamais stocké : seul un pseudonyme p_<16 hex> l'est.
- Pseudonyme = HMAC-SHA256(clé secrète, nom normalisé). Sans la clé, on ne peut pas
  retrouver un nom en essayant une liste de pseudos connus.
- La clé vient de la variable d'environnement META_PSEUDO_KEY (secret GitHub en CI).
  Elle doit rester la même dans le temps pour qu'un joueur garde le même pseudonyme.
- Sans clé, l'import refuse les noms de joueurs (option --anonymous pour les ignorer).

Normalisation (schéma « pseudo-v2 », correction C4)
---------------------------------------------------
Seules des variantes de présentation sont réunies, jamais des noms simplement ressemblants :
  - forme Unicode (NFKC), casse, accents ;
  - espaces et ponctuation supprimés (« Alice Martin », « alice.martin », « ALICE_MARTIN »,
    « Alice-Martin », « alice  martin » -> même pseudonyme) ;
  - symboles et émojis supprimés.
Ne sont PAS réunis automatiquement : inversion prénom/nom, initiales, surnoms, fautes de frappe,
étiquettes d'équipe. Ces cas passent par la table d'équivalences validée à la main
(identities.py, meta/db/identity_links.jsonl).
"""
import hashlib
import hmac
import os
import unicodedata

ENV = "META_PSEUDO_KEY"
SCHEME = "pseudo-v2"


class PseudoKeyMissing(Exception):
    pass


def normalize_player(name):
    s = unicodedata.normalize("NFKC", str(name or "")).casefold()
    s = unicodedata.normalize("NFD", s)
    return "".join(c for c in s if c.isalnum() and not unicodedata.combining(c))


def get_key():
    k = os.environ.get(ENV)
    if not k or len(k) < 16:
        raise PseudoKeyMissing(f"{ENV} absente ou trop courte (16 caractères minimum)")
    return k.encode()


def pseudonym(name, key):
    n = normalize_player(name)
    if not n:
        return None
    return "p_" + hmac.new(key, n.encode(), hashlib.sha256).hexdigest()[:16]
