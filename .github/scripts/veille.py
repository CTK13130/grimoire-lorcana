#!/usr/bin/env python3
"""Veille du Grimoire Lorcana.

Relève ce qui demande une intervention à la main : logo d'un nouveau chapitre, nom français
manquant, nouvelle rareté ou nouvelle encre sans icône, nouveau groupe de promos, source de
données en panne. Le résultat (alertes.json) est publié sur la branche « data » pour la veille
faite par Claude : l'appli ne le télécharge jamais et ne l'affiche nulle part.

Usage : veille.py --cards www/data/cards.json --prev <ancienne branche data> --html www/index.html
                  --veille /tmp/veille --out alertes.json [--today AAAA-MM-JJ]
"""
import argparse
import datetime as dt
import json
import os
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    PARIS = ZoneInfo("Europe/Paris")
except Exception:  # pragma: no cover
    PARIS = dt.timezone(dt.timedelta(hours=1))

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]
ORDRE = {"probleme": 0, "a_faire": 1, "a_surveiller": 2, "info": 3}
RARFR = {"commune": "common", "inhabituelle": "uncommon", "peucommune": "uncommon", "tresrare": "superrare",
         "legendaire": "legendary", "enchantee": "enchanted", "epique": "epic", "iconique": "iconic"}


def charger(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def jour(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except Exception:
        return None


def fdate(s):
    d = jour(s)
    return f"{d.day}{'er' if d.day == 1 else ''} {MOIS[d.month - 1]} {d.year}" if d else "date inconnue"


def slug(s):
    s = unicodedata.normalize("NFD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60]


def norm_rar(s):
    # même règle que normRar() dans l'appli
    s = re.sub(r"[^a-z]", "", unicodedata.normalize("NFD", str(s or "")).lower())
    return RARFR.get(s, s)


def chapitre(c):
    # même règle que chap() dans l'appli : une promo est rangée dans le chapitre de sa carte
    return str(c.get("setCode") or "")


def cle(c):
    pg = c.get("promoGrouping")
    return f"{pg}-{c.get('number')}" if pg else f"{c.get('setCode')}-{c.get('number')}"


def lire_appli(html):
    """Logos, icônes et noms déjà intégrés dans l'appli."""
    out = {"cmark": set(), "rimg": set(), "inks": set(), "inkfr": {}, "setfr": set()}
    m = re.search(r'<script[^>]*id="imgdb"[^>]*>(.*?)</script>', html, re.S)
    if m:
        db = json.loads(m.group(1))
        out["cmark"] = set(db.get("CMARK") or {})
        out["rimg"] = set(db.get("RIMG") or {})
    m = re.search(r"const INKS=\{(.*?)\};", html, re.S)
    if m:
        out["inks"] = set(re.findall(r"(\w+):\[", m.group(1)))
    m = re.search(r"const INKFR=\{(.*?)\};", html, re.S)
    if m:
        out["inkfr"] = {k.lower(): v for k, v in re.findall(r"'?([^':,{}]+)'?:'(\w+)'", m.group(1))}
    m = re.search(r"let SETFR=\{(.*?)\};", html, re.S)
    if m:
        out["setfr"] = set(re.findall(r"'(\w+)':", m.group(1)))
    return out


def norm_ink(s, app):
    s = str(s or "").strip()
    return app["inkfr"].get(s.lower()) or (s[:1].upper() + s[1:].lower() if s else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cards", required=True)
    ap.add_argument("--prev", default="")
    ap.add_argument("--html", required=True)
    ap.add_argument("--veille", default="/tmp/veille")
    ap.add_argument("--out", required=True)
    ap.add_argument("--run", default="")
    ap.add_argument("--event", default="")
    ap.add_argument("--today", default="")
    a = ap.parse_args()

    maintenant = dt.datetime.now(PARIS)
    auj = jour(a.today) or maintenant.date()
    neuf = charger(a.cards)
    ancien = charger(os.path.join(a.prev, "cards.json")) if a.prev else None
    anc_al = charger(os.path.join(a.prev, "alertes.json")) if a.prev else None
    noms = charger(os.path.join(a.veille, "sets.json")) or {}
    app = lire_appli(Path(a.html).read_text(encoding="utf-8"))
    alertes = []

    def ajoute(ident, niveau, titre, detail=""):
        alertes.append({"id": ident, "niveau": niveau, "titre": titre, "detail": detail})

    # 1. sources de données en panne
    try:
        incidents = [l.strip() for l in open(os.path.join(a.veille, "incidents.txt"), encoding="utf-8") if l.strip()]
    except Exception:
        incidents = []
    for l in dict.fromkeys(incidents):
        tete, _, reste = l.partition(" : ")
        niveau = "a_surveiller" if tete.startswith("Images de cartes") else "probleme"
        ajoute("source:" + slug(tete), niveau, tete, reste)
    if neuf is None:
        b = (ancien or {}).get("built", "")
        ajoute("donnees:non-reconstruites", "probleme", "Base de cartes non reconstruite ce matin",
               f"Les téléphones gardent la base précédente (du {fdate(b)})." if b else "Aucune base précédente trouvée.")
    doc = neuf or ancien
    if not doc:
        return ecrire(a, maintenant, auj, alertes, anc_al, None)

    cartes = [c for c in doc.get("cards", []) if c.get("setCode") is not None and c.get("number") is not None]
    sets = doc.get("sets") or {}
    par_chap, hors_promo = Counter(), Counter()
    for c in cartes:
        par_chap[chapitre(c)] += 1
        if not c.get("promoGrouping"):
            hors_promo[chapitre(c)] += 1

    # 2. chapitres et quêtes : logo, nom français, date de sortie
    codes = {k for k in sets if re.fullmatch(r"\d+|Q\d+", k)} | {k for k in par_chap if re.fullmatch(r"\d+|Q\d+", k)}
    for code in sorted(codes, key=lambda k: (not k.isdigit(), int(re.sub(r"\D", "", k) or 0))):
        s = sets.get(code, {})
        nom = s.get("name") or f"Chapitre {code}"
        lib = f"chapitre {code}" if code.isdigit() else f"quête {code}"
        n, n0 = par_chap[code], hors_promo[code]
        # l'appli montre un chapitre dès son avant-première en France (prereleaseDate), sinon dès sa sortie
        date_connue = "releaseDate" in s or "prereleaseDate" in s
        lanc = jour(s.get("releaseDate"))
        sortie = jour(s.get("prereleaseDate")) or lanc
        ap_txt = f" (avant-première ; sortie officielle le {fdate(lanc)})" if lanc and sortie and lanc > sortie else ""
        sorti = (sortie is not None and sortie <= auj) if date_connue else n > 0
        dans = (sortie - auj).days if sortie else None
        bientot = dans is not None and 0 < dans <= 30
        if code not in app["cmark"] and (sorti or bientot or n > 0):
            ajoute(f"logo:{code}", "a_faire", f"Logo du {lib} « {nom} » à intégrer",
                   "Le classeur affiche son nom en texte à la place du logo." if sorti else
                   f"Il apparaît dans l'appli le {fdate(sortie)}{ap_txt} : sans logo, son classeur affichera le nom en texte.")
        if (sorti or bientot or n > 0) and code.isdigit() and noms.get("fr") is not None \
                and code not in (noms.get("fr") or {}) and code not in app["setfr"]:
            ajoute(f"nomfr:{code}", "a_faire", f"Nom français du {lib} inconnu", f"L'appli affichera « {nom} ».")
        if n > 0 and date_connue and not sorti:
            quand = f"jusqu'au {fdate(sortie)}{ap_txt}" if sortie else "tant que sa date de sortie n'est pas annoncée"
            ajoute(f"avenir:{code}", "info", f"{lib.capitalize()} « {nom} » : {n} carte{'s' if n > 1 else ''} déjà connue{'s' if n > 1 else ''}",
                   f"Masqué{'e' if code.startswith('Q') else ''} dans l'appli {quand}.")
        elif dans == 0:
            ajoute(f"sortie:{code}", "info", f"Le {lib} « {nom} » apparaît aujourd'hui dans l'appli",
                   f"Avant-première aujourd'hui, sortie officielle le {fdate(lanc)}." if ap_txt else "Sortie aujourd'hui.")
        elif bientot:
            ajoute(f"sortie:{code}", "info", f"Le {lib} « {nom} » apparaîtra dans l'appli le {fdate(sortie)}",
                   (f"Avant-première ce jour-là, sortie officielle le {fdate(lanc)}." if ap_txt else "Jour de sa sortie."))
        if sorti and n0 == 0 and date_connue:
            ajoute(f"vide:{code}", "a_surveiller", f"Le {lib} « {nom} » est sorti mais la base n'a encore aucune carte",
                   "Il apparaîtra dans l'appli dès que LorcanaJSON les aura ajoutées.")

    # 3. raretés et encres sans icône dans l'appli
    rars, inks = defaultdict(list), defaultdict(list)
    for c in cartes:
        r = norm_rar(c.get("rarity"))
        if r and r not in app["rimg"]:
            rars[r].append(c)
        for i in str(c.get("color") or "").split("-"):
            k = norm_ink(i, app)
            if k and k not in app["inks"]:
                inks[k].append(c)
    for r, l in rars.items():
        ex = l[0].get("name", "") + (" - " + l[0]["version"] if l[0].get("version") else "")
        ajoute(f"rarete:{r}", "a_faire", f"Nouvelle rareté « {l[0].get('rarity')} » sans icône", f"{len(l)} carte(s), par ex. {ex}.")
    for k, l in inks.items():
        ajoute(f"encre:{slug(k)}", "a_faire", f"Nouvelle encre « {k} » inconnue de l'appli", f"{len(l)} carte(s) : pas de couleur ni de filtre pour elle.")

    # 4. promos : nouveaux groupes, groupes sans nom
    grp = Counter(str(c["promoGrouping"]) for c in cartes if c.get("promoGrouping"))
    anc_grp = {str(c["promoGrouping"]) for c in (ancien or {}).get("cards", []) if c.get("promoGrouping")} if ancien else set(grp)
    for g, n in sorted(grp.items()):
        if g not in anc_grp:
            ajoute(f"promo:{g}", "info", f"Nouveau groupe de promos {g} : {n} carte{'s' if n > 1 else ''}",
                   "Rangées dans le classeur de leur chapitre.")

    # 4 bis. symboles des promos que le robot n'a pas su reconnaître (promo_symbols.py)
    SYMFR = {"d": "promo standard", "globe": "globe du Challenge", "quete": "Quête des Illumineurs", "tour": "tour",
             "d23": "D23", "d23expo": "D23 Expo", "d100": "Disney100", "couronne": "couronne", "qcercle": "cercle étoilé",
             "livre": "livre", "gencon": "Gen Con 2023", "gamescom": "Gamescom 2023", "carre": "carré multicolore"}
    sy = charger(os.path.join(a.veille, "symboles.json")) or {}
    for x in sy.get("a_verifier", []):
        dev = SYMFR.get(x.get("devine"), x.get("devine") or "")
        ajoute(f"symbole:{x.get('id')}", "a_faire", f"Symbole de la promo {x.get('id')} « {x.get('nom')} » à vérifier",
               (f"Ressemble au symbole « {dev} » (comme {x.get('comme')}), sans certitude. " if dev else "")
               + "En attendant, la carte garde le symbole promo standard.")

    # 5. nouvelles cartes depuis la base précédente
    if ancien and neuf:
        avant = {cle(c) for c in ancien.get("cards", [])}
        nv = Counter()
        for c in cartes:
            if cle(c) not in avant:
                nv[c.get("promoGrouping") or chapitre(c)] += 1
        if nv:
            tot = sum(nv.values())
            det = ", ".join(f"{k} : {v}" for k, v in sorted(nv.items(), key=lambda x: -x[1]))
            ajoute(f"nouvelles:{auj.isoformat()}", "info", f"{tot} nouvelle{'s' if tot > 1 else ''} carte{'s' if tot > 1 else ''} dans la base", det)

    return ecrire(a, maintenant, auj, alertes, anc_al, doc)


def ecrire(a, maintenant, auj, alertes, anc_al, doc):
    avant = {x["id"]: x for x in (anc_al or {}).get("alertes", [])}
    for x in alertes:
        p = avant.get(x["id"])
        x["depuis"] = (p or {}).get("depuis") or auj.isoformat()
        x["nouveau"] = p is None
    alertes.sort(key=lambda x: (ORDRE.get(x["niveau"], 9), not x["nouveau"], x["id"]))
    out = {"genere": maintenant.isoformat(timespec="seconds"), "jour": auj.isoformat(), "evenement": a.event,
           "run": a.run, "base": (doc or {}).get("built", ""), "alertes": alertes,
           "resolues": [v["titre"] for k, v in avant.items() if k not in {x["id"] for x in alertes} and v.get("niveau") != "info"]}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    lignes = [f"### Veille du {fdate(auj)}"] + [f"- **{x['niveau']}**{' (nouveau)' if x['nouveau'] else ''} : {x['titre']}"
                                                + (f" — {x['detail']}" if x["detail"] else "") for x in alertes]
    if not alertes:
        lignes.append("Rien à signaler.")
    print("\n".join(lignes))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(lignes) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
