#!/usr/bin/env python3
"""Symbole imprimé sur chaque carte promo / spéciale (Disney100, D23, Challenge, Quête…).

Ajoute le champ « sym » aux cartes de cards.json :
- carte déjà vérifiée à la main (.github/data/symboles-promos.json → « cartes ») : symbole repris tel quel ;
- nouvelle carte : symbole reconnu sur son image (plus proche empreinte de référence) si la
  ressemblance est nette, sinon la carte garde le symbole promo standard et la veille le signale.

Usage : promo_symbols.py --cards www/data/cards.json --img www/img --refs .github/data/symboles-promos.json
                         [--veille /tmp/veille]
"""
import argparse
import base64
import json
import math
import os
import re
import unicodedata
from PIL import Image


def nr(s):
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFD", str(s or "")).lower())


def cle(c):
    # même identifiant que l'appli (id) et que l'étape d'intégration des cartes
    pg = c.get("promoGrouping")
    if pg:
        return f"{pg}-{c.get('number')}"
    sp = "special" in nr(c.get("rarity")) and str(c.get("setCode")).isdigit()
    return ("S" if sp else "") + f"{c.get('setCode')}-{c.get('number')}"


def concernee(c):
    return bool(c.get("promoGrouping")) or nr(c.get("rarity")) in ("special", "promo")


def empreinte(path, lieu):
    im = Image.open(path).convert("RGB")
    if lieu:  # les cartes Lieu sont rangées tournées : on les remet à l'horizontale
        im = im.rotate(-90, expand=True)
    w, h = im.size
    cx = w // 2
    z = im.crop((cx - 22, h - 36, cx + 22, h - 4)).convert("L").resize((22, 16), Image.BILINEAR)
    v = [float(x) for x in z.tobytes()]
    m = sum(v) / len(v)
    sd = math.sqrt(sum((x - m) ** 2 for x in v) / len(v)) + 1e-6
    return [max(-127, min(127, round((x - m) / sd * 20))) / 20 for x in v]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cards", required=True)
    ap.add_argument("--img", required=True)
    ap.add_argument("--refs", required=True)
    ap.add_argument("--veille", default="")
    a = ap.parse_args()

    with open(a.cards, encoding="utf-8") as f:
        doc = json.load(f)
    with open(a.refs, encoding="utf-8") as f:
        R = json.load(f)
    seuil = float(R.get("seuil", 11))
    connus = R.get("cartes", {})
    refs = []
    for s, ident, b in R.get("refs", []):
        raw = base64.b64decode(b)
        refs.append((s, ident, [(x - 256 if x > 127 else x) / 20 for x in raw]))

    stats = {"verifie": 0, "reconnu": 0, "inconnu": 0, "sans_image": 0}
    a_verifier = []
    for c in doc.get("cards", []):
        if not concernee(c):
            continue
        k = cle(c)
        if k in connus:
            c["sym"] = connus[k]
            stats["verifie"] += 1
            continue
        p = os.path.join(a.img, k + ".webp")
        if not os.path.isfile(p):
            stats["sans_image"] += 1
            continue
        lieu = bool(re.search(r"Lieu|Location", str(c.get("type", ""))))
        try:
            e = empreinte(p, lieu)
        except Exception as err:  # image illisible : on laisse le symbole standard
            print("image illisible :", k, err)
            continue
        best = min(((math.sqrt(sum((x - y) ** 2 for x, y in zip(e, v))), s, ident) for s, ident, v in refs), default=None)
        nom = (c.get("name") or "") + (" - " + c["version"] if c.get("version") else "")
        if best and best[0] <= seuil:
            c["sym"] = best[1]
            stats["reconnu"] += 1
            print(f"symbole reconnu : {k} {nom} → {best[1]} (comme {best[2]}, écart {best[0]:.1f})")
        else:
            stats["inconnu"] += 1
            a_verifier.append({"id": k, "nom": nom, "devine": best[1] if best else "", "comme": best[2] if best else "",
                               "ecart": round(best[0], 1) if best else None})
            print(f"symbole à vérifier : {k} {nom} (ressemble à {best[1] if best else '?'}, écart {best[0]:.1f})" if best else f"symbole à vérifier : {k}")

    with open(a.cards, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    if a.veille:
        os.makedirs(a.veille, exist_ok=True)
        with open(os.path.join(a.veille, "symboles.json"), "w", encoding="utf-8") as f:
            json.dump({"stats": stats, "a_verifier": a_verifier}, f, ensure_ascii=False)
    print("symboles des promos :", stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
