#!/usr/bin/env python3
"""Empreintes des cartes pour le scanner (moteur v2) → www/data/scan2.bin

Pour chaque image de carte (www/img/<id>.webp) :
- une empreinte binaire de l'illustration (112 bits) : sert à retrouver la carte n'importe où dans l'image
  de la caméra (décalée, plus petite, plus grande) ;
- une vignette grise 24x16 de l'illustration seule (sans la bordure ni le texte) : sert à vérifier la
  carte et à la recaler précisément, quelle que soit la langue de la carte ;
- un numéro de « groupe d'illustration » : les cartes qui partagent la même illustration (rééditions,
  promos) ont le même, pour que le scanner propose le choix de la version au lieu d'hésiter.

Les cartes Lieu sont rangées tournées d'un quart de tour : leur illustration est lue dans le sens de la
carte (paysage), sur la zone qui lui correspond.

Format de scan2.bin (petit-boutiste) : « GLS2 », n, taille du JSON, JSON {"v":2,"ids":[...],"grp":[...],"lay":[...]}
complété à un multiple de 4, puis n x 16 octets d'empreintes, puis n x 384 octets de vignettes (gris 0-255, ligne par ligne).

Usage : scan_fingerprints.py --img www/img --cards www/data/cards.json --out www/data/scan2.bin
"""
import argparse, json, os, re, struct, hashlib, unicodedata
import numpy as np
from PIL import Image

TW, TH = 24, 16            # vignette de vérification : l'illustration
TTW, TTH = 6, 4            # tuiles de la vignette (4 x 4 tuiles de 24 pixels)
KEEP = 14                  # tuiles gardées dans le score (les 2 pires sont ignorées : reflets, doigts…)
HC, HR = 8, 8              # grille de l'empreinte binaire (sur l'illustration)
ART = (.06, .06, .94, .50)  # zone de l'illustration dans une carte normale
LIEU = (.04, .045, .96, .55)  # zone de l'illustration d'une carte Lieu, une fois remise en paysage
TWIN = .80                 # score de vérification au-dessus duquel deux cartes ont la même illustration


def fingerprint(im, lieu=False):
    """im : image PIL de la carte entière, telle que rangée. Renvoie (bits 112 booléens, vignette 24x16 float32)."""
    g = im.convert("L")
    z = ART
    if lieu:   # le haut de la carte paysage est à gauche de l'image rangée : un quart de tour la redresse
        g = g.transpose(Image.ROTATE_270)
        z = LIEU
    w, h = g.size
    art = g.crop((round(z[0] * w), round(z[1] * h), round(z[2] * w), round(z[3] * h)))
    thumb = np.asarray(art.resize((TW, TH), Image.BOX), np.float32)
    c = np.asarray(art.resize((HC, HR), Image.BOX), np.float32)
    return hash_bits(c), thumb


def hash_bits(c):
    """c : grille HR x HC de gris moyens → 112 bits (voisin de droite plus clair, puis voisin du dessous plus clair)."""
    return np.concatenate([(c[:, :-1] < c[:, 1:]).ravel(), (c[:-1, :] < c[1:, :]).ravel()])


def highpass(t):
    """vignettes (n, 16, 24) → log puis retrait de la moyenne locale 7x7 : insensible à l'éclairage"""
    x = np.log(t + 16.0)
    n, H, W = x.shape
    c = np.zeros((n, H + 1, W + 1))
    c[:, 1:, 1:] = x.cumsum(1).cumsum(2)
    out = np.empty_like(x)
    for y in range(H):
        y0, y1 = max(0, y - 3), min(H, y + 4)
        for xx in range(W):
            x0, x1 = max(0, xx - 3), min(W, xx + 4)
            out[:, y, xx] = x[:, y, xx] - (c[:, y1, x1] - c[:, y0, x1] - c[:, y1, x0] + c[:, y0, x0]) / ((y1 - y0) * (x1 - x0))
    return out


def tiles_norm(t, tw=TTW, th=TTH):
    """vignettes (n, H, W) → tuiles centrées-réduites (n, nb_tuiles, th*tw) du passe-haut"""
    x = highpass(np.asarray(t, np.float64))
    n, H, W = x.shape
    x = x.reshape(n, H // th, th, W // tw, tw).transpose(0, 1, 3, 2, 4).reshape(n, (H // th) * (W // tw), th * tw)
    x = x - x.mean(2, keepdims=True)
    return (x / (np.sqrt((x * x).sum(2, keepdims=True)) + .05)).astype(np.float32)


def score(q, r, keep=KEEP):
    """score de vérification : moyenne des meilleures tuiles. q : (a, 16, 24), r : (b, 16, 24) → (a, b)"""
    A = np.einsum("atk,btk->tab", q, r)
    A.sort(axis=0)
    return A[A.shape[0] - keep:].mean(0)


def groups(thumbs):
    """cartes de même illustration : composantes connexes sur le score de vérification entre cartes"""
    x = tiles_norm(thumbs)
    par = list(range(len(x)))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i0 in range(0, len(x), 256):
        s = score(x[i0:i0 + 256], x)
        ii, jj = np.where(s > TWIN)
        for i, j in zip(ii, jj):
            if i0 + i < j:
                par[find(i0 + i)] = find(j)
    roots = {}
    return [roots.setdefault(find(i), len(roots)) for i in range(len(x))]


def nr(s):
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFD", str(s or "")).lower())


def cle(c):
    # même identifiant que l'appli et que l'étape d'intégration des cartes
    pg = c.get("promoGrouping")
    if pg:
        return f"{pg}-{c.get('number')}"
    sp = "special" in nr(c.get("rarity")) and str(c.get("setCode")).isdigit()
    return ("S" if sp else "") + f"{c.get('setCode')}-{c.get('number')}"


def pack(ids, bits, thumbs, grp, lay):
    n = len(ids)
    hb = np.zeros((n, 16), np.uint8)
    hb[:, :14] = np.packbits(bits, axis=1)
    tb = np.clip(np.round(thumbs), 0, 255).astype(np.uint8).reshape(n, -1)
    js = json.dumps({"v": 2, "ids": ids, "grp": grp, "lay": lay}, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    return b"GLS2" + struct.pack("<II", n, len(js)) + js + hb.tobytes() + tb.tobytes()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--img", required=True)
    ap.add_argument("--cards", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    lieux = set()
    if a.cards:
        with open(a.cards, encoding="utf-8") as f:
            for c in json.load(f).get("cards", []):
                if re.search(r"Lieu|Location", str(c.get("type", ""))):
                    lieux.add(cle(c))
    ids = sorted(f[:-5] for f in os.listdir(a.img) if f.endswith(".webp"))
    ok, B, T = [], [], []
    for k in ids:
        try:
            b, t = fingerprint(Image.open(os.path.join(a.img, k + ".webp")), k in lieux)
        except Exception as e:
            print("empreinte impossible :", k, e)
            continue
        ok.append(k)
        B.append(b)
        T.append(t)
    if not ok:
        raise SystemExit("aucune image de carte")
    T = np.array(T, np.float32)
    grp = groups(T)
    data = pack(ok, np.array(B), T, grp, [1 if k in lieux else 0 for k in ok])
    with open(a.out, "wb") as f:
        f.write(data)
    with open(os.path.splitext(a.out)[0] + ".json", "w") as f:
        json.dump({"n": len(ok), "taille": len(data), "h": hashlib.sha1(data).hexdigest()[:16]}, f)
    multi = len(grp) - len(set(grp))
    print(f"{len(ok)} empreintes v2 pour le scanner ({len(data) // 1024} Ko), dont {sum(k in lieux for k in ok)} lieux ; "
          f"{len(set(grp))} illustrations distinctes, {multi} cartes partagent celle d'une autre")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
