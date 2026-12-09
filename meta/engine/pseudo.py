"""Pseudonymisation des joueurs.

- Le nom du joueur n'est jamais stocké : seul un pseudonyme p_<16 hex> l'est.
- Pseudonyme = HMAC-SHA256(clé secrète, nom normalisé). Sans la clé, on ne peut pas
  retrouver un nom en essayant une liste de pseudos connus.
- La clé vient de la variable d'environnement META_PSEUDO_KEY (secret GitHub en CI).
  Elle doit rester la même dans le temps pour qu'un joueur garde le même pseudonyme.
- Sans clé, l'import refuse les noms de joueurs (option --anonymous pour les ignorer).
"""
import hashlib
import hmac
import os
import re
import unicodedata

ENV = "META_PSEUDO_KEY"


class PseudoKeyMissing(Exception):
    pass


def normalize_player(name):
    s = unicodedata.normalize("NFKC", str(name or "")).casefold()
    return re.sub(r"\s+", " ", s).strip()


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
