"""Index de cartes en lecture seule, construit sur la base existante (data/cards.json).

Le moteur ne crée, ne modifie et n'invente aucune carte :
- card_id(c) reproduit exactement l'identifiant de l'appli (fonction key() du build) ;
- ckey(c) reproduit la fonction ckey() de l'appli : même carte fonctionnelle, réimpressions comprises ;
- une ligne de decklist est associée à un identifiant existant, ou signalée comme non reconnue.

Identifiants conservés : si la source donne l'impression exacte « (12-79) », cet identifiant est gardé
(id_origin = "source"). Sinon l'impression canonique de la carte est choisie (id_origin = "resolved") :
chapitre numéroté le plus récent, puis numéro le plus bas ; promos et spéciales en dernier.
Les analyses regroupent toujours par ckey.
"""
import json
import re
import unicodedata

INKS_FR = {
    "ambre": "Amber", "amber": "Amber",
    "amethyste": "Amethyst", "amethyst": "Amethyst",
    "emeraude": "Emerald", "emerald": "Emerald",
    "rubis": "Ruby", "ruby": "Ruby",
    "saphir": "Sapphire", "sapphire": "Sapphire",
    "acier": "Steel", "steel": "Steel",
}


def strip_accents(s):
    return unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode()


def norm_name(s):
    """Clé de recherche tolérante : minuscules, sans accents ni ponctuation."""
    return re.sub(r"[^a-z0-9]", "", strip_accents(str(s or "").lower()))


def card_id(c):
    """Identifiant de l'appli (copie de key() dans .github/workflows/android.yml)."""
    pg = c.get("promoGrouping")
    if pg:
        return f"{pg}-{c.get('number')}"
    r = strip_accents(c.get("rarity") or "").lower()
    sp = "special" in r and str(c.get("setCode")).isdigit()
    return ("S" if sp else "") + f"{c.get('setCode')}-{c.get('number')}"


def full_name(c):
    v = c.get("version") or ""
    return (c.get("name") or "") + (" - " + v if v else "")


def ckey(c):
    """Copie de ckey() de l'appli : String(full(c)).toLowerCase().replace(/\\s+-\\s+/g,' ').trim()."""
    return re.sub(r"\s+-\s+", " ", full_name(c).lower()).strip()


def inks_of(c):
    col = c.get("color") or ""
    out = []
    for part in col.split("-"):
        k = INKS_FR.get(strip_accents(part).lower().strip())
        if k and k not in out:
            out.append(k)
    return sorted(out)


def _rank(cid):
    """Ordre de préférence de l'impression canonique : chapitre numéroté le plus récent,
    puis numéro le plus bas ; promos et spéciales en dernier."""
    s, _, n = cid.partition("-")
    num = int(n) if n.isdigit() else 9999
    if s.isdigit():
        return (0, -int(s), num, cid)
    return (1, 0, num, cid)


LINE_RE = [
    re.compile(r"^\s*(\d+)\s*[xX×]?\s+(.+?)\s*$"),     # 4 Nom / 4x Nom / 4 × Nom
    re.compile(r"^\s*(.+?)\s+[xX×]\s*(\d+)\s*$"),      # Nom x4
]
ID_RE = re.compile(r"\(\s*([A-Za-z]*\d*[A-Za-z]*-?\d+)\s*\)\s*$")


class DeckError(ValueError):
    pass


NEG_RE = re.compile(r"^-\d|\s[xX×]\s*-\s*\d+$")
BULLET_RE = re.compile(r"^[-*•]\s+(?=\d)")   # puce de liste « - 4 Nom » (pas un signe moins)


def parse_line(line):
    """Retourne (qté, nom, id_source) ou None si la ligne n'est pas une ligne de carte.
    Lève DeckError si la quantité est nulle ou négative."""
    line = line.strip()
    if not line or line.startswith(("#", "//")):
        return None
    line = BULLET_RE.sub("", line)
    if NEG_RE.search(line):
        raise DeckError(f"quantité négative dans la ligne « {line} »")
    for i, rx in enumerate(LINE_RE):
        m = rx.match(line)
        if m:
            q, nm = (m.group(1), m.group(2)) if i == 0 else (m.group(2), m.group(1))
            sid = None
            mi = ID_RE.search(nm)
            if mi:
                sid = mi.group(1)
                nm = nm[:mi.start()].strip()
            if int(q) <= 0:
                raise DeckError(f"quantité nulle dans la ligne « {line} »")
            return int(q), nm, sid
    return None


class CardIndex:
    def __init__(self, cards, en_cards=None):
        self.by_id = {}
        self.by_name = {}
        self.by_ckey = {}
        xid = {}
        for c in cards:
            cid = card_id(c)
            if cid in self.by_id:
                raise ValueError(f"identifiant de carte en double dans la base : {cid}")
            self.by_id[cid] = c
            self.by_ckey.setdefault(ckey(c), set()).add(cid)
            ex = c.get("externalLinks") or {}
            for f in ("cardmarketId", "tcgPlayerId"):
                if ex.get(f):
                    xid[(f, ex[f])] = cid
            for nm in {full_name(c), (c.get("name") or "") + " " + (c.get("version") or "")}:
                if nm.strip():
                    self.by_name.setdefault(norm_name(nm), set()).add(cid)
        # variantes d'écriture d'une même carte (« Hadès » / « Hades ») : un seul groupe d'analyse
        fam = {}
        for k, ids in self.by_ckey.items():
            fam.setdefault(norm_name(k), []).append((len(ids), k != strip_accents(k), k))
        self.alias = {}
        for variants in fam.values():
            rep = max(variants)[2]
            for _, _, k in variants:
                self.alias[k] = rep
        # noms anglais reliés aux cartes de la base par les identifiants Cardmarket / TCGplayer
        for c in en_cards or []:
            ex = c.get("externalLinks") or {}
            cid = xid.get(("cardmarketId", ex.get("cardmarketId"))) or xid.get(("tcgPlayerId", ex.get("tcgPlayerId")))
            if not cid:
                continue
            for nm in {c.get("fullName"), (c.get("name") or "") + " " + (c.get("version") or "")}:
                if nm and nm.strip():
                    self.by_name.setdefault(norm_name(nm), set()).add(cid)

    @classmethod
    def load(cls, cards_path, en_path=None):
        with open(cards_path, encoding="utf-8") as f:
            data = json.load(f)
        cards = data["cards"] if isinstance(data, dict) else data
        en = None
        if en_path:
            with open(en_path, encoding="utf-8") as f:
                e = json.load(f)
            en = e["cards"] if isinstance(e, dict) else e
        return cls(cards, en)

    def ckey_of(self, cid):
        """Clé de regroupement des analyses : ckey() de l'appli, les variantes d'écriture
        d'une même carte (accents, ponctuation) étant réunies sous une seule clé."""
        return self.alias[ckey(self.by_id[cid])]

    def printings(self, group_key):
        return sorted((c for k, ids in self.by_ckey.items() if self.alias[k] == group_key for c in ids), key=_rank)

    def resolve(self, name, source_id=None):
        """Retourne (card_id, id_origin, None) ou (None, None, raison)."""
        if source_id:
            sid = source_id.upper() if not source_id[0].isdigit() else source_id
            if sid in self.by_id:
                c = self.by_id[sid]
                if not name or norm_name(name) in {norm_name(full_name(c))} or sid in self.by_name.get(norm_name(name), ()):
                    return sid, "source", None
                return None, None, f"identifiant {sid} ne correspond pas au nom « {name} »"
        cands = self.by_name.get(norm_name(name), set())
        if not cands:
            return None, None, "carte inconnue"
        keys = {self.ckey_of(c) for c in cands}
        if len(keys) > 1:
            return None, None, "nom ambigu : " + ", ".join(sorted(keys))
        # impression canonique parmi toutes les impressions de la même carte
        return self.printings(keys.pop())[0], "resolved", None

    def parse_deck(self, text):
        """Lit une decklist texte. Retourne (cartes, non_reconnues, ignorées).
        cartes : liste de {card_id, qty, id_origin} (une même carte peut apparaître sous plusieurs impressions)."""
        agg, unresolved, ignored = {}, [], []
        for raw in (text or "").splitlines():
            p = parse_line(raw)
            if p is None:
                if raw.strip() and not raw.strip().startswith(("#", "//")):
                    ignored.append(raw.strip())
                continue
            q, nm, sid = p
            cid, origin, why = self.resolve(nm, sid)
            if not cid:
                unresolved.append({"line": raw.strip(), "qty": q, "reason": why})
                continue
            k = (cid, origin)
            agg[k] = agg.get(k, 0) + q
        cards = [{"card_id": c, "qty": q, "id_origin": o} for (c, o), q in sorted(agg.items())]
        return cards, unresolved, ignored
