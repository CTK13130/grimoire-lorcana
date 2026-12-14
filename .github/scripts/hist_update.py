#!/usr/bin/env python3
"""Historique des prix Cardmarket jour par jour (branche « data », dossier hist/).

À chaque passage de android.yml, la tendance du jour (normale et brillante) de chaque carte
est ajoutée à l'historique existant. Les cartes sont réparties en 16 fichiers selon
idCardmarket % 16, pour que l'appli ne télécharge que le petit fichier de la carte affichée.

Format de hist/<k>.json :
  {"d0": "AAAA-MM-JJ", "p": {"<idCardmarket>": [[centimes normale…], [centimes brillante…]]}}
L'indice i de chaque tableau correspond au jour d0 + i ; null = pas de relevé ce jour-là.
"""
import argparse, datetime as dt, json, os

SHARDS = 16
MAX_DAYS = 400  # au-delà, les jours les plus anciens sont retirés

ap = argparse.ArgumentParser()
ap.add_argument("--prices", required=True)
ap.add_argument("--old", default="")
ap.add_argument("--out", required=True)
a = ap.parse_args()

prices = json.load(open(a.prices))
day = dt.date.fromisoformat(str(prices.get("date") or dt.date.today().isoformat())[:10])
os.makedirs(a.out, exist_ok=True)


def cents(v):
    try:
        v = float(v)
        return int(round(v * 100)) if v > 0 else None
    except Exception:
        return None


rows = prices.get("p") or {}
total = 0
for k in range(SHARDS):
    path_old = os.path.join(a.old, f"{k}.json") if a.old else ""
    h = None
    if path_old and os.path.exists(path_old):
        try:
            h = json.load(open(path_old))
        except Exception:
            h = None
    if not h or "d0" not in h:
        h = {"d0": day.isoformat(), "p": {}}
    d0 = dt.date.fromisoformat(h["d0"])
    i = (day - d0).days
    if i < 0:  # guide plus ancien que l'historique : on n'écrit rien
        json.dump(h, open(os.path.join(a.out, f"{k}.json"), "w"), separators=(",", ":"))
        continue
    for cmid, v in rows.items():
        try:
            if int(cmid) % SHARDS != k:
                continue
        except Exception:
            continue
        cur = h["p"].setdefault(str(cmid), [[], []])
        for j, col in ((0, 2), (1, 3)):  # tendance normale, tendance brillante
            s = cur[j]
            if len(s) <= i:
                s.extend([None] * (i + 1 - len(s)))
            s[i] = cents(v[col]) if len(v) > col else None
        total += 1
    # fenêtre glissante
    n = max((max(len(s[0]), len(s[1])) for s in h["p"].values()), default=0)
    if n > MAX_DAYS:
        cut = n - MAX_DAYS
        h["d0"] = (d0 + dt.timedelta(days=cut)).isoformat()
        for s in h["p"].values():
            s[0] = s[0][cut:]
            s[1] = s[1][cut:]
    # retire les cartes sans aucune valeur
    h["p"] = {c: s for c, s in h["p"].items() if any(x is not None for x in s[0] + s[1])}
    json.dump(h, open(os.path.join(a.out, f"{k}.json"), "w"), separators=(",", ":"))

print(f"Historique des prix : relevé du {day} ajouté pour {total} cartes")
