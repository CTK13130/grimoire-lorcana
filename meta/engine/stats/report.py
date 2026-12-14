"""Rapport HTML des sorties (étape 1, palier C, tâche C5).

render(dossier, jeu) construit une page HTML autonome à partir des deux fichiers écrits, et
d'eux seuls : aucun accès au dossier de données. Styles intégrés, aucun script, aucune ressource
ni adresse externe, aucune clé de personne ; mise en page lisible sur un téléphone. Même entrée,
même page, octet pour octet (aucune date d'horloge).

Contenu : vérification de la paire (reader.verify_publication), moteur et empreintes, règles de
lecture, indicateurs par fichier et par statut, population, périmètres et effectifs, exclusions
(nombre d'enregistrements écartés et nombre de motifs, séparément : un même enregistrement peut
porter plusieurs motifs), formats refusés, politique de population ; mention « Données
fictives » hors real.
"""
import html
import json
import os

from ..population import REASONS
from . import reader as RD

E = html.escape
DATASET_LABEL = {"real": "Données réelles", "test": "Données fictives (test)",
                 "simulation": "Données fictives (simulation)"}
UNIT_LABEL = {"entries": "Participations", "matches": "Matchs", "lists": "Listes"}
CSS = """
:root{--ink:#1d1d1b;--quiet:#5f5e5a;--line:#dcdad3;--ok:#1f7a4d;--no:#b3261e;--warn:#8a5a00;--bg:#fbfaf7;--tint:#f1efe8}
@media (prefers-color-scheme: dark){:root{--ink:#ecebe6;--quiet:#a9a79f;--line:#3a3935;--ok:#6fcf97;--no:#f28b82;--warn:#f2c46d;--bg:#1b1b19;--tint:#262624}}
*{box-sizing:border-box} body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 -apple-system,system-ui,"Segoe UI",Roboto,sans-serif}
main{max-width:760px;margin:0 auto;padding:16px} h1{font-size:22px;margin:4px 0 8px} h2{font-size:18px;margin:26px 0 8px}
p,li{margin:6px 0} .small{font-size:13px;color:var(--quiet)} .badge{display:inline-block;background:var(--tint);border:1px solid var(--line);border-radius:6px;padding:2px 8px;font-size:13px;margin:2px 4px 2px 0}
.ok{color:var(--ok);font-weight:600} .no{color:var(--no);font-weight:600} .warn{color:var(--warn);font-weight:600}
.card{border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:10px 0} .card-t{font-weight:600}
dl{display:grid;grid-template-columns:auto 1fr;gap:2px 12px;margin:6px 0;font-size:14px} dt{color:var(--quiet)} dd{margin:0;min-width:0}
code{font-family:ui-monospace,Menlo,monospace;font-size:12.5px;word-break:break-all}
ul.small{padding-left:20px}
"""


def _dl(pairs):
    return "<dl>" + "".join(f"<dt>{E(str(k))}</dt><dd>{v}</dd>" for k, v in pairs) + "</dl>"


def _code(x):
    return f"<code>{E(str(x))}</code>"


def _reason(r):
    return f"{E(REASONS.get(r, r))} <span class='small'>({E(r)})</span>"


def render(out_dir, dataset):
    """Texte HTML du rapport de la publication `dataset` du dossier `out_dir`."""
    n = RD.names(dataset)
    problems = RD.verify_publication(out_dir, dataset)
    docs = {}
    for kind in ("public", "expert"):
        p = os.path.join(out_dir, n[kind])
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                try:
                    docs[kind] = json.load(f)
                except ValueError:
                    pass
    pub, exp = docs.get("public"), docs.get("expert")
    parts = []
    parts.append(f"<h1>Sorties du Meta Engine</h1><p><span class='badge'>{E(DATASET_LABEL.get(dataset, dataset))}</span>"
                 f"<span class='badge'>{E(n['public'])}</span><span class='badge'>{E(n['expert'])}</span></p>")
    if problems:
        parts.append("<div class='card'><div class='card-t no'>Publication non valide</div><ul class='small'>"
                     + "".join(f"<li>{E(x)}</li>" for x in problems) + "</ul></div>")
    else:
        parts.append("<div class='card'><div class='card-t ok'>Publication complète et valide</div>"
                     "<p class='small'>Aucun journal d'écriture, deux fichiers de la même exécution, fichier expert lié "
                     "au fichier publiable, chaque indicateur dans le bon fichier et du bon jeu. Ce contrôle vérifie la "
                     "cohérence des fichiers, pas leur authenticité.</p></div>")
    if not (pub and exp):
        return _page(parts)
    m = pub["moteur"]
    parts.append("<h2>Moteur et empreintes</h2>" + _dl(
        [("Version", E(m["version"])), ("Canal", E(m["canal"])), ("Code", _code(m["code_sha256"])),
         ("Exécution", _code(pub["execution_sha256"]))] + [(k, _code(v)) for k, v in sorted(exp["empreintes"].items())]))
    rules = pub["regles_de_lecture"]
    rl = []
    for lecteur, r in sorted(rules["lecteurs"].items()):
        comp = "; ".join(f"{a} toujours avec {b}" for a, b in sorted(r["complements"].items())) or "aucun"
        rl.append(f"<div class='card'><div class='card-t'>{E(lecteur)}</div><p class='small'>Liste blanche : "
                  f"{E(', '.join(r['liste_blanche']))}</p><p class='small'>Complément obligatoire : {E(comp)}</p></div>")
    parts.append("<h2>Règles de lecture</h2><p class='small'>Lu seulement : statut « " + E(rules["statut_admis"])
                 + " », niveau " + E(", ".join(rules["niveaux_admis"])) + ". La liste blanche ne fait que filtrer : "
                 "un identifiant bloqué par le registre, la grille ou une méthode n'est jamais lisible.</p>" + "".join(rl))
    inds = []
    for kind, doc in (("public", pub), ("expert", exp)):
        rows = doc["indicateurs"]
        if not rows:
            inds.append(f"<p>{E(n[kind])} : <b>aucun indicateur</b>.</p>")
            continue
        items = []
        for i in rows:
            lvl = (i.get("reliability") or {}).get("level")
            why = (i.get("refusal") or {}).get("code")
            items.append(f"<li>{_code(i['id'])} — {E(i['status'])}" + (f", niveau {E(lvl)}" if lvl else "")
                         + (f", motif {_code(why)}" if why else "") + "</li>")
        inds.append(f"<p>{E(n[kind])} : {len(rows)} indicateur(s)</p><ul class='small'>{''.join(items)}</ul>")
    parts.append("<h2>Indicateurs</h2><p class='small'>Étape 1 : aucun indicateur de module n'est calculé.</p>"
                 + "".join(inds))
    pop = exp["population"]

    def motifs(d):
        return sum(d.values())
    ent_x = pop["entries_total"] - pop["entries_counted"]
    mat_x = pop["matches_total"] - pop["matches_counted"]
    parts.append("<h2>Population</h2>" + _dl([
        ("Participations", f"{pop['entries_counted']} comptées sur {pop['entries_total']} ; {ent_x} écartées, "
                           f"{motifs(pop['entries_excluded_by_reason'])} motifs"),
        ("Listes utilisables", f"{pop['decks_usable']} ; {motifs(pop['decks_excluded_by_reason'])} participations "
                               "comptées sans liste utilisable"),
        ("Matchs", f"{pop['matches_counted']} comptés sur {pop['matches_total']} ; {mat_x} écartés, "
                   f"{motifs(pop['matches_excluded_by_reason'])} motifs")])
                 + "<p class='small'>Un même enregistrement peut porter plusieurs motifs d'exclusion (par exemple "
                   "« absorbé par une fusion » et « tournoi non actif ») : il est écarté une seule fois et compte une "
                   "fois par motif. Le nombre de motifs peut donc dépasser le nombre d'enregistrements écartés ; les "
                   "effectifs comptés ne comptent jamais un enregistrement écarté.</p>")
    per = []
    for s in exp["perimetres"]:
        sc = s["scope"]
        dims = ", ".join(f"{k} {sc[k] if sc[k] is not None else '—'}" for k in
                         ("format", "period_id", "phase", "best_of", "definitions_version"))
        ref = ", ".join(s["refus"]) or "aucun"
        per.append(f"<div class='card'><div class='card-t'>{_code(s['id'])}</div><p class='small'>{E(dims)}</p>" + _dl([
            ("Participations", s["participations"]), ("Matchs", s["matchs"]), ("Listes conformes", s["listes_conformes"]),
            ("Sans pseudonyme", s["sans_pseudonyme"]), ("Tournois", s["tournois"]),
            ("Sources", E(", ".join(s["sources"])) + (" (source unique)" if s["source_unique"] else "")),
            ("Refus", f"<span class='{'no' if s['refus'] else 'ok'}'>{E(ref)}</span>")]) + "</div>")
    parts.append("<h2>Périmètres</h2>" + "".join(per))
    exc = []
    for fmt, units in sorted(exp["exclusions"].items()):
        for unit, reasons in sorted(units.items()):
            if reasons:
                n = exp["enregistrements_exclus"].get(fmt, {}).get(unit, 0)
                what = {"entries": "participations écartées", "matches": "matchs écartés",
                        "lists": "participations comptées sans liste utilisable"}[unit]
                exc.append(f"<div class='card'><div class='card-t'>{E(fmt)} · {E(UNIT_LABEL.get(unit, unit))}</div>"
                           f"<p class='small'><b>{n}</b> {E(what)} · <b>{sum(reasons.values())}</b> motifs</p>"
                           "<ul class='small'>" + "".join(f"<li>{_reason(r)} : <b>{k}</b></li>"
                                                         for r, k in sorted(reasons.items())) + "</ul></div>")
    parts.append("<h2>Exclusions par motif</h2>" + ("".join(exc) or "<p>Aucune.</p>"))
    fr = []
    for fmt, d in sorted(exp["formats_refuses"].items()):
        det = "; ".join(f"{UNIT_LABEL.get(u, u).lower()} : {v['inconnues']} sur {v['total']} de période inconnue"
                        for u, v in sorted(d["detail"].items()))
        fr.append(f"<li>{E(fmt)} — {_code(d['motif'])} ({E(det)})</li>")
    parts.append("<h2>Formats refusés</h2>" + (f"<ul>{''.join(fr)}</ul>" if fr else "<p>Aucun.</p>"))
    parts.append("<h2>Politique de population</h2>" + _dl([(k, E(json.dumps(v))) for k, v in
                                                           sorted(exp["politique_population"].items())]))
    parts.append("<p class='small'>Page construite à partir des deux fichiers de sortie seulement ; aucune donnée "
                 "personnelle, aucun script, aucune ressource externe.</p>")
    return _page(parts)


def _page(parts):
    return ("<!DOCTYPE html>\n<html lang=\"fr\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<title>Sorties du Meta Engine</title><style>" + CSS + "</style></head><body><main>"
            + "".join(parts) + "</main></body></html>\n")
