"""Dédoublonnage.

Tournois — niveaux de correspondance entre un tournoi importé et un tournoi existant :

  certain   même identifiant d'événement chez la même source,
            ou, avec un organisateur commun clairement identifié : même nom informatif,
            même date, même format, même nombre de joueurs connu, pas de pays différent
            -> fusion automatique
  probable  organisateur commun clairement identifié, pas de pays différent, noms informatifs
            très proches (>= 0,80) sans élément contradictoire, dates à 1 jour près, même format,
            nombres de joueurs compatibles (écart <= max(2, 5 %) ou l'un inconnu)
            -> fusion automatique, signalée « à confirmer » dans le journal des fusions
  incertain dates à 3 jours près, format compatible, et noms informatifs proches (>= 0,55)
            ou même organisateur le même jour ; c'est aussi le niveau maximal quand il manque
            un organisateur commun, quand les pays diffèrent ou quand les noms se contredisent
            -> aucune fusion : tournoi « en attente » et demande de validation manuelle
  ambigu    plusieurs candidats plausibles impossibles à départager (voir best_match)
            -> aucune fusion, validation manuelle avec la liste des candidats

Règles de prudence sur les noms (correction C1) :
  - les mots génériques (tournoi, weekly, cup, boutique, store, ligue…), les mots vides,
    les nombres et les lettres isolées ne sont pas « informatifs » ;
  - un nom sans mot informatif (« Tournoi Lorcana », « Weekly », « Boutique A ») ne constitue
    jamais une preuve de correspondance ;
  - l'inclusion d'un nom dans l'autre ne compte que si le plus court a au moins deux mots
    informatifs ;
  - deux noms qui ont chacun un élément absent de l'autre (« Boutique A » / « Boutique B »,
    « … Paris » / « … Lyon ») se contredisent : pas de fusion automatique.

Un indice contradictoire fort (formats différents, nombres de joueurs très différents,
dates à plus de 3 jours) exclut toute correspondance. Chaque candidat garde ses raisons
(noms, organisateur, pays, dates, joueurs) dans la demande de validation ou le journal.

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

# mots vides : ignorés partout
# (les lettres isolées ne sont pas des mots vides : « Boutique A » / « Boutique B » doivent se contredire)
STOP = {"the", "de", "du", "la", "le", "les", "des", "at", "au", "aux", "of", "en", "et", "and", "chez", "by", "par"}
# mots génériques : gardés pour détecter les contradictions, jamais comptés comme preuve
GENERIC = {
    "lorcana", "disney", "tcg", "tournament", "tournaments", "tournoi", "tournois", "weekly", "hebdo",
    "hebdomadaire", "monthly", "mensuel", "mensuelle", "daily", "cup", "coupe", "league", "ligue",
    "challenge", "championship", "championnat", "championnats", "set", "store", "boutique", "magasin",
    "shop", "open", "event", "evenement", "casual", "competitif", "competitive", "local", "locale",
    "night", "soiree", "saison", "season", "core", "infinity", "constructed", "construit", "draft",
    "sealed", "scelle", "game", "games", "jeu", "jeux", "qualifier", "qualif", "top", "final", "finale",
    "edition", "special", "speciale", "play", "hub", "ravensburger", "official", "officiel", "officielle",
    "premier", "regional", "regionals", "national", "nationals", "lundi", "mardi", "mercredi", "jeudi",
    "vendredi", "samedi", "dimanche", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday",
}
MIN_TOKENS_FOR_INCLUSION = 2


def _tokens(s):
    s = strip_accents(str(s or "").lower())
    return [w for w in re.sub(r"[^a-z0-9]+", " ", s).split() if w not in STOP]


def norm_title(s):
    return " ".join(_tokens(s))


def informative(tokens):
    return [w for w in tokens if w not in GENERIC and not w.isdigit() and len(w) >= 3]


def name_analysis(a, b):
    """Analyse de deux noms de tournoi.
    Retourne {"similarity", "evidence" (bool), "conflict" (bool), "reasons" [..]}."""
    ta, tb = _tokens(a), _tokens(b)
    ia, ib = informative(ta), informative(tb)
    reasons = []
    conflict = bool(set(ta) - set(tb)) and bool(set(tb) - set(ta))
    if conflict:
        reasons.append("noms contradictoires : " + ", ".join(sorted(set(ta) ^ set(tb))))
    if not ia or not ib:
        reasons.append("nom générique ou trop court : aucune preuve par le nom")
        return {"similarity": 0.0, "evidence": False, "conflict": conflict, "reasons": reasons}
    sa, sb = " ".join(ia), " ".join(ib)
    if sa == sb:
        sim = 1.0
    else:
        seq = difflib.SequenceMatcher(None, sa, sb).ratio()
        A, B = set(ia), set(ib)
        jac = len(A & B) / len(A | B)
        inc = 0.0
        small, big = (A, B) if len(A) <= len(B) else (B, A)
        if len(small) >= MIN_TOKENS_FOR_INCLUSION and small <= big:
            inc = 0.9   # le nom le plus court (au moins deux mots informatifs) est contenu dans l'autre
        sim = round(max(seq, jac, inc), 4)
    reasons.append(f"similarité des noms {sim:.2f}")
    return {"similarity": sim, "evidence": True, "conflict": conflict, "reasons": reasons}


def name_similarity(a, b):
    return name_analysis(a, b)["similarity"]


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


def _key(s):
    return re.sub(r"[^a-z0-9]", "", strip_accents(str(s or "").lower()))


def organizer_relation(a, b):
    """common (même organisateur, clairement identifié des deux côtés) | different | missing."""
    oa, ob = _key(a.get("organizer")), _key(b.get("organizer"))
    if not oa or not ob:
        return "missing"
    return "common" if oa == ob else "different"


def country_relation(a, b):
    ca, cb = _key(a.get("country")), _key(b.get("country"))
    if not ca or not cb:
        return "unknown"
    return "same" if ca == cb else "different"


def match_level(new, old):
    """Retourne (niveau, score, raisons). niveau : certain | probable | uncertain | None.

    BO1 / BO3 différents (P5) : jamais de rapprochement automatique ni de séparation silencieuse.
    Si les autres indices rapprochent les deux tournois, le niveau est ramené à « uncertain » :
    une demande de validation est obligatoire (la fusion elle-même reste refusée tant que
    l'incohérence n'est pas corrigée). Même règle pour un format différent quand l'identifiant
    d'événement est le même."""
    if new.get("dataset") != old.get("dataset"):
        return None, 0.0, ["jeux de données différents"]                  # étape 0
    ba, bb = (new.get("structure") or {}).get("best_of"), (old.get("structure") or {}).get("best_of")
    fa, fb = new.get("format"), old.get("format")
    contradictions = []
    if ba and bb and ba != bb:
        contradictions.append(f"nombres de manches différents (BO{ba} / BO{bb}) : validation obligatoire")
    for sid, eid in (new.get("external_ids") or {}).items():
        if eid and (old.get("external_ids") or {}).get(sid) == eid:
            if fa and fb and fa != fb:
                contradictions.append(f"formats différents ({fa} / {fb}) malgré le même identifiant : validation obligatoire")
            if contradictions:
                return "uncertain", 1.0, [f"même identifiant {sid}:{eid}"] + contradictions
            return "certain", 1.0, [f"même identifiant {sid}:{eid}"]
    if fa and fb and fa != fb:
        return None, 0.0, ["formats différents"]
    level, score, reasons = _match_level_core(new, old)
    if level and contradictions:
        return "uncertain", score, reasons + contradictions
    return level, score, reasons + contradictions


def _match_level_core(new, old):
    try:
        d = _days(new["date"], old["date"])
    except (KeyError, ValueError, TypeError):
        return None, 0.0, ["date manquante"]
    if d > 3:
        return None, 0.0, ["dates éloignées"]
    pa, pb = new.get("players"), old.get("players")
    if pa and pb and abs(pa - pb) > max(8, 0.25 * max(pa, pb)):
        return None, 0.0, ["nombres de joueurs très différents"]
    na = name_analysis(new.get("name"), old.get("name"))
    org = organizer_relation(new, old)
    country = country_relation(new, old)
    sim = na["similarity"]
    reasons = na["reasons"] + [f"écart {d} j", f"organisateur : {org}", f"pays : {country}",
                               f"joueurs : {pa if pa is not None else '?'} / {pb if pb is not None else '?'}"]
    auto_ok = org == "common" and country != "different" and na["evidence"] and not na["conflict"]
    if not auto_ok:
        why = []
        if org != "common":
            why.append("pas d'organisateur commun identifié")
        if country == "different":
            why.append("pays différents")
        if na["conflict"]:
            why.append("noms contradictoires")
        if not na["evidence"]:
            why.append("nom insuffisant")
        reasons.append("fusion automatique exclue : " + ", ".join(why))
    if auto_ok and sim == 1.0 and set(_tokens(new.get("name"))) == set(_tokens(old.get("name"))) \
            and d == 0 and _players_ok(pa, pb, strict=True):
        return "certain", 1.0, reasons + ["nom, date, format, organisateur et joueurs identiques"]
    if auto_ok and d <= 1 and sim >= 0.80 and _players_ok(pa, pb, strict=False):
        return "probable", sim, reasons
    if na["evidence"] and sim >= 0.55:
        return "uncertain", sim, reasons
    if org == "common" and d == 0:
        return "uncertain", max(sim, 0.5), reasons + ["même organisateur le même jour"]
    return None, sim, reasons


AMBIGUITY_MARGIN = 0.05   # écart de score en dessous duquel deux candidats sont jugés indiscernables


def best_match(new, candidates):
    """Rapprochement d'un tournoi importé avec les tournois existants (hors tournois fusionnés
    et rejetés : un tournoi rejeté n'est jamais candidat, voir rejected_lookalikes).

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
      - un candidat encore en attente de validation est toujours ramené à « incertain »
    « ambiguous » et « uncertain » exigent une validation manuelle.
    """
    found = []
    for old in candidates:
        if old.get("status") in ("merged", "rejected"):
            continue
        lvl, score, why = match_level(new, old)
        if lvl and old.get("status") == "pending_review":
            # un tournoi lui-même en attente de décision ne peut pas recevoir de fusion automatique
            lvl, why = "uncertain", why + ["candidat en attente de validation : fusion automatique impossible"]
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


def rejected_lookalikes(new, candidates):
    """Tournois rejetés qui ressembleraient au tournoi importé (même règles que best_match).
    Ils ne sont jamais rapprochés ni réactivés : l'import les signale seulement par un
    avertissement. Retourne [{"id", "level", "score", "reason"}] du plus au moins proche."""
    out = []
    for old in candidates:
        if old.get("status") != "rejected":
            continue
        lvl, score, _ = match_level(new, old)
        if lvl:
            out.append({"id": old["id"], "level": lvl, "score": score,
                        "reason": (old.get("rejection") or {}).get("reason")})
    rank = {"certain": 0, "probable": 1, "uncertain": 2}
    return sorted(out, key=lambda f: (rank[f["level"]], -f["score"], f["id"]))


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
