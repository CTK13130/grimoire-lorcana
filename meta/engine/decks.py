"""Validation des decklists (correction C6).

Trois notions distinctes, enregistrées sur chaque participation :

  reçue      une liste a été fournie (même si aucune carte n'a pu être reconnue)
  complète   reçue, et TOUTES ses lignes sont reconnues dans la base de cartes
             (son contenu est entièrement connu) — sans préjuger du nombre de cartes
  conforme   complète, et respecte les règles de construction contrôlées ici :
               - au moins 60 cartes ;
               - au plus 4 exemplaires d'une même carte (regroupement par ckey), sauf limite
                 différente écrite sur la carte elle-même (lue dans son texte, jamais supposée) ;
               - au plus 2 encres (une carte bicolore compte ses deux encres).

Une liste peut être complète sans être conforme (59 cartes, 5 exemplaires, 3 encres…).
Une liste non conforme est conservée telle quelle, avec la liste de ses problèmes (issues).

Non contrôlé ici : la légalité des cartes dans un format donné (Core / Infinity), qui dépend des
périodes de méta et n'est renseignée que pour Core dans la base.
"""
import re

MIN_CARDS = 60
DEFAULT_MAX_COPIES = 4
MAX_INKS = 2

# limites d'exemplaires écrites sur les cartes (textes français et anglais de la base)
_LIMIT_PATTERNS = [
    (re.compile(r"n'importe quel nombre de (?:copies|exemplaires) de .{1,80}? dans votre deck", re.I), None),
    (re.compile(r"any number of (?:copies of )?.{0,80}?(?:in|cards named) .{0,40}?deck", re.I), None),
    (re.compile(r"jusqu'à (\d+) (?:copies|exemplaires) de .{1,80}? dans votre deck", re.I), "n"),
    (re.compile(r"up to (\d+) copies of .{1,80}? in your deck", re.I), "n"),
    (re.compile(r"au maximum que (\d+) exemplaires de .{1,80}? dans votre deck", re.I), "n"),
    (re.compile(r"only have (?:up to )?(\d+) copies of .{1,80}? in your deck", re.I), "n"),
]
UNLIMITED = 10 ** 6


def copy_limit(card):
    """Limite d'exemplaires d'une carte : 4 par défaut, ou la limite écrite sur la carte."""
    text = re.sub(r"\s+", " ", card.get("fullText") or "")
    for rx, kind in _LIMIT_PATTERNS:
        m = rx.search(text)
        if m:
            return UNLIMITED if kind is None else int(m.group(1))
    return DEFAULT_MAX_COPIES


def check_cards(cards, index):
    """Contrôle d'un contenu de cartes reconnues. Retourne {total, inks, issues[]}."""
    from .cards import inks_of
    total = sum(c["qty"] for c in cards)
    by_key, limit = {}, {}
    inks = set()
    for c in cards:
        card = index.by_id[c["card_id"]]
        k = index.ckey_of(c["card_id"])
        by_key[k] = by_key.get(k, 0) + c["qty"]
        limit[k] = min(limit.get(k, UNLIMITED), copy_limit(card))
        inks.update(inks_of(card))
    issues = []
    if total < MIN_CARDS:
        issues.append({"code": "under_60", "total": total})
    over = {k: {"qty": q, "max": limit[k]} for k, q in sorted(by_key.items()) if q > limit[k]}
    if over:
        issues.append({"code": "too_many_copies", "cards": over})
    if len(inks) > MAX_INKS:
        issues.append({"code": "too_many_inks", "inks": sorted(inks)})
    return {"total": total, "inks": sorted(inks), "issues": issues}


def validate(received, cards, unresolved, index):
    """Validation d'une liste telle que reçue pour une participation."""
    if not received:
        return {"received": False, "complete": False, "conform": False, "total": 0, "inks": [], "issues": []}
    chk = check_cards(cards, index) if cards else {"total": 0, "inks": [], "issues": []}
    issues = list(chk["issues"])
    if unresolved:
        issues.insert(0, {"code": "unknown_cards", "lines": len(unresolved),
                          "qty": sum(u["qty"] for u in unresolved if isinstance(u.get("qty"), int))})
    if not cards:
        issues.insert(0, {"code": "no_identified_card"})
    complete = bool(cards) and not unresolved
    return {"received": True, "complete": complete, "conform": complete and not chk["issues"],
            "total": chk["total"], "inks": chk["inks"], "issues": issues}
