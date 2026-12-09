"""Dédoublonnage.

Tournois — trois niveaux de correspondance entre un tournoi importé et un tournoi existant :

  certain   même identifiant d'événement dans la même source,
            ou même nom normalisé + même date + même format + même nombre de joueurs connu
            (et pas d'organisateur contradictoire)
            -> fusion automatique
  probable  dates à 1 jour près, même format, noms très proches (similarité >= 0,80),
            nombres de joueurs compatibles (écart <= max(2, 5 %) ou l'un inconnu),
            pas d'organisateur contradictoire
            -> fusion automatique, signalée « à confirmer » dans le journal des fusions
  incertain dates à 3 jours près, format compatible, et noms proches (>= 0,55)
            ou même organisateur le même jour
            -> aucune fusion : le tournoi est mis « en attente » et une demande de validation
               manuelle est créée (meta/db/reviews.jsonl)
  ambigu    plusieurs candidats plausibles impossibles à départager (voir best_match)
            -> aucune fusion, validation manuelle avec la liste des candidats

Un indice contradictoire fort (formats différents, nombres de joueurs très différents,
dates à plus de 3 jours) exclut toute correspondance.

Decklists — adressées par leur contenu : empreinte SHA-1 des couples (identifiant, quantité) triés.
Deux joueurs avec exactement la même liste partagent le même enregistrement.
Une seconde empreinte « fonctionnelle » (par ckey) regroupe les listes identiques
qui ne diffèrent que par les impressions.
"""
import datetime
import difflib
import hashlib
import re

from .cards import strip_accents

STOP = {"lorcana", "disney", "tournament", "tournoi", "the", "de", "du", "la", "le", "les", "des", "at", "a", "@", "tcg"}


def norm_title(s):
    s = strip_accents(str(s or "").lower())
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(w for w in s.split() if w not in STOP)


def name_similarity(a, b):
    a, b = norm_title(a), norm_title(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    seq = difflib.SequenceMatcher(None, a, b).ratio()
    ta, tb = set(a.split()), set(b.split())
    jac = len(ta & tb) / len(ta | tb)
    inc = 0.9 * len(ta & tb) / min(len(ta), len(tb))  # un nom contenu dans l'autre (« … 2026 », « … Top 8 »)
    return round(max(seq, jac, inc), 4)


def _days(a, b):
    da = datetime.date.fromisoformat(a)
    db = datetime.date.fromisoformat(b)
    return abs((da - db).days)


def _players_ok(pa, pb, strict):
    if pa is None or pb is None:
        return not strict
    if strict:
        return pa == pb
    return abs(pa - pb) <= max(2, round(0.05 * max(pa, pb)))


def _org_conflict(a, b):
    oa, ob = norm_title(a.get("organizer")), norm_title(b.get("organizer"))
    return bool(oa and ob and oa != ob and name_similarity(oa, ob) < 0.8)


def match_level(new, old):
    """Retourne (niveau, score, raisons). niveau : certain | probable | uncertain | None."""
    reasons = []
    for sid, eid in (new.get("external_ids") or {}).items():
        if eid and (old.get("external_ids") or {}).get(sid) == eid:
            return "certain", 1.0, [f"même identifiant {sid}:{eid}"]
    fa, fb = new.get("format"), old.get("format")
    if fa and fb and fa != fb:
        return None, 0.0, ["formats différents"]
    try:
        d = _days(new["date"], old["date"])
    except (KeyError, ValueError):
        return None, 0.0, ["date manquante"]
    if d > 3:
        return None, 0.0, ["dates éloignées"]
    pa, pb = new.get("players"), old.get("players")
    if pa and pb and abs(pa - pb) > max(8, 0.25 * max(pa, pb)):
        return None, 0.0, ["nombres de joueurs très différents"]
    sim = name_similarity(new.get("name"), old.get("name"))
    org_conflict = _org_conflict(new, old)
    reasons.append(f"similarité des noms {sim:.2f}, écart {d} j")
    if (norm_title(new.get("name")) == norm_title(old.get("name")) and d == 0 and fa == fb
            and _players_ok(pa, pb, strict=True) and not org_conflict):
        return "certain", 1.0, reasons + ["nom, date, format et joueurs identiques"]
    if d <= 1 and fa == fb and sim >= 0.80 and _players_ok(pa, pb, strict=False) and not org_conflict:
        return "probable", sim, reasons
    same_org_day = d == 0 and norm_title(new.get("organizer")) and norm_title(new.get("organizer")) == norm_title(old.get("organizer"))
    if sim >= 0.55 or same_org_day:
        if org_conflict:
            reasons.append("organisateurs différents")
        return "uncertain", sim, reasons
    return None, sim, reasons


AMBIGUITY_MARGIN = 0.05   # écart de score en dessous duquel deux candidats sont jugés indiscernables


def best_match(new, candidates):
    """Rapprochement d'un tournoi importé avec les tournois existants (hors tournois fusionnés).

    Retourne None (aucun candidat) ou un dict :
      {"level": "certain" | "probable" | "uncertain" | "ambiguous",
       "target": tournoi retenu (certain / probable) ou None,
       "candidates": [{"id", "level", "score", "reasons"}, ...] triés du plus au moins proche}

    Aucun candidat n'est choisi arbitrairement :
      - deux candidats « certains », ou un « certain » sans identifiant d'événement commun
        concurrencé par un « probable » de score quasi égal            -> ambiguous
      - deux candidats « probables » ou plus                           -> ambiguous
      - un « probable » et un « incertain » de score quasi égal        -> ambiguous
      - seulement des « incertains »                                   -> uncertain
    « ambiguous » et « uncertain » exigent une validation manuelle.
    """
    found = []
    for old in candidates:
        if old.get("status") == "merged":
            continue
        lvl, score, why = match_level(new, old)
        if lvl:
            found.append({"id": old["id"], "level": lvl, "score": score, "reasons": why, "_t": old})
    if not found:
        return None
    rank = {"certain": 0, "probable": 1, "uncertain": 2}
    found.sort(key=lambda f: (rank[f["level"]], -f["score"], f["id"]))
    pub = [{k: v for k, v in f.items() if k != "_t"} for f in found]
    certs = [f for f in found if f["level"] == "certain"]
    probs = [f for f in found if f["level"] == "probable"]
    uncs = [f for f in found if f["level"] == "uncertain"]

    def res(level, target=None):
        return {"level": level, "target": target["_t"] if target else None, "candidates": pub}

    if len(certs) > 1:
        return res("ambiguous")
    if certs:
        c = certs[0]
        by_event_id = c["reasons"][0].startswith("même identifiant")
        rivals = [p for p in probs if p["score"] >= c["score"] - AMBIGUITY_MARGIN]
        return res("ambiguous") if rivals and not by_event_id else res("certain", c)
    if len(probs) > 1:
        return res("ambiguous")
    if probs:
        p = probs[0]
        rivals = [u for u in uncs if u["score"] >= p["score"] - AMBIGUITY_MARGIN]
        return res("ambiguous") if rivals else res("probable", p)
    return res("uncertain")


def deck_fingerprint(cards):
    s = ";".join(f"{c['card_id']}:{c['qty']}" for c in sorted(cards, key=lambda x: x["card_id"]))
    return hashlib.sha1(s.encode()).hexdigest()


def functional_fingerprint(cards, index):
    agg = {}
    for c in cards:
        k = index.ckey_of(c["card_id"])
        agg[k] = agg.get(k, 0) + c["qty"]
    s = ";".join(f"{k}:{q}" for k, q in sorted(agg.items()))
    return hashlib.sha1(s.encode()).hexdigest()
