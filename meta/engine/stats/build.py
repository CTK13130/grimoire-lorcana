"""Construction de grille-v1.json et registre-v1.json à partir des exports figés du cahier rev 84.

Entrées (jamais modifiées par ce script) :
  stats/sources/cahier-rev84-grille.json   tableau « Règles de fiabilité », règles générales et
                                           phrases citées, recopiés de la révision 84 ;
  stats/sources/cahier-rev84-listes.json   lignes « Indicateurs » des modules 1 à 6, tableau
                                           « Listes blanches », phrase « Jamais sur une liste
                                           blanche ».
Sorties : stats/grille-v1.json, stats/registre-v1.json.

Les textes sont recopiés tels quels. Seule la table INTERP ci-dessous est interprétée :
rattachement d'une ligne à un identifiant (validé le 10 décembre), seuils lus dans la phrase,
effet des remarques, évaluation des conditions de refus, renvois, méthode exigée. Chaque nombre
et chaque texte de condition est vérifié contre la phrase d'origine par les tests.

Évaluation des conditions « Refus si » (correction du 10 décembre) : une condition est évaluée
par le moteur quand ses données sont dans l'indicateur (valeur, échantillon, effectif minimum de
la ligne), sinon elle doit être évaluée par le module. Une condition non évaluée ou non calculable
bloque l'indicateur ; elle n'est jamais tenue pour fausse.

Utilisation :
  python3 -m meta.engine.stats.build           # reconstruit les deux fichiers
  python3 -m meta.engine.stats.build --check   # vérifie, sans rien écrire, qu'ils sont identiques
"""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(HERE, "sources")
GRID_EXPORT = os.path.join(SOURCES, "cahier-rev84-grille.json")
LISTS_EXPORT = os.path.join(SOURCES, "cahier-rev84-listes.json")
GRID_OUT = os.path.join(HERE, "grille-v1.json")
REGISTRY_OUT = os.path.join(HERE, "registre-v1.json")


def canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha(obj):
    return hashlib.sha256(canon(obj).encode("utf-8")).hexdigest()


def dump(obj):
    """Écriture stable : clés triées, indentation 1, UTF-8, saut de ligne final."""
    return json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


# ------------------------------------------------------------ interprétation ----
D = {"F": 5, "M": 10, "B": 20}
DEF = {"kind": "defaut", **D}


def mins(F, M, B, unit):
    return {"kind": "effectif", "F": F, "M": M, "B": B, "unit": unit}


def pts(F, M, B):
    return {"kind": "points", "F": F, "M": M, "B": B}


LOG = {"kind": "log", "F": "0,60", "M": "0,40", "B": "0,25"}

INTERP = {
    1: dict(id="perf.wr", minimums=mins(15, 30, 60, "participations de A ayant au moins un match suisse décisif hors miroir"),
            width=pts(12, 8, 5), diversity=DEF),
    2: dict(id="perf.pilot_level", minimums=mins(15, 30, 60, "matchs hors A"), width=pts(12, 8, 5), diversity=DEF),
    3: dict(id="perf.gwr", minimums=mins(30, 60, 120, "matchs BO3"), width=pts(12, 8, 5), diversity=DEF),
    4: dict(id="perf.draw_rate", minimums=mins(30, 60, 120, "matchs"), width=pts(5, 3, 2), diversity=DEF,
            remark_effect="anecdotique"),
    5: dict(id="matchup.observed", minimums=mins(20, 40, 80, "matchs"), width=pts(12, 8, 5), diversity=DEF),
    6: dict(id="matchup.estimated"),
    7: dict(id="meta.share", minimums=mins(50, 100, 200, "participations"),
            width={"kind": "selon_la_part", "seuil_part": "10", "part_haute": pts(5, 3, 2),
                   "part_basse": {"kind": "relative", "F": 60, "M": 40, "B": 25}},
            diversity={"kind": "tournois", **D}, remark_effect="plafond_F"),
    8: dict(id="perf.top_conversion", minimums=mins(5, 10, 20, "Attendu"), width=LOG, diversity=DEF,
            remark_effect="plafond_F"),
    9: dict(id="perf.percentile", minimums=mins(15, 30, 60, "participations"), width=pts(12, 8, 5), diversity=DEF),
    10: dict(id="perf.top_cut"),
    11: dict(id="perf.variant_wr", minimums=mins(15, 30, 60, "participations"), width=pts(12, 8, 5), diversity=DEF,
             refusal_ref=1),
    12: dict(id="perf.compare", minimums={"kind": "composants_au_moins_F"}, width={"kind": "selection_BY"},
             diversity=DEF, method_required="BY"),
    13: dict(id="deck.inclusion", minimums=mins(15, 30, 60, "listes"), width=pts(12, 8, 5), diversity=DEF,
             remark_effect="plafond_F"),
    14: dict(id="deck.lift", minimums=mins(15, 30, 60, "listes par groupe"), width=LOG, diversity=DEF),
    15: dict(id="deck.consensus", minimums=mins(10, 20, 40, "listes"), width={"kind": "sans_objet"},
             diversity={"kind": "personnes", **D}),
    16: dict(id="meta.diversity", minimums=mins(50, 100, 200, "participations"),
             width={"kind": "relative", "F": 30, "M": 20, "B": 10}, diversity={"kind": "tournois", **D}),
    17: dict(id=None, minimums=mins(30, 50, 100, "listes étiquetées"),
             width={"kind": "borne_basse", "F": 85, "M": 90, "B": 95}, diversity={"kind": "personnes", **D}),
    18: dict(id="evo.delta", minimums={"kind": "composants_au_moins_F"}, width={"kind": "renvoi"},
             diversity={"kind": "renvoi"}, method_required="BY"),
    19: dict(id="evo.slope", minimums={"kind": "effectif", "F": 4, "M": 5, "B": 6, "unit": "périodes"},
             width={"kind": "convention_provisoire"}),
    # ligne 20 : « Toutes les cases utilisées au moins F » et « Celle des cases » restent sans
    # interprétation validée : aucun classement automatique (correction du 10 décembre)
    20: dict(id="matchup.ev_observed", minimums={"kind": "composants_au_moins_F"},
             width={**pts(12, 8, 5), "condition": "u ≤ 0,10"}, diversity={"kind": "renvoi"},
             remark_effect="exploratoire", interpretation_en_attente="Toutes les cases utilisées au moins F ; "
                                                                      "Celle des cases"),
    21: dict(id="matchup.ev_modeled", refusal_ref=20),
    22: dict(id="perf.card_association", diversity={"kind": "section_C7"}),
}

# Conditions évaluées par le moteur, avec leurs données (le reste : module).
#   valeur_0_ou_1             value de l'indicateur égale à 0 ou à 1
#   grappes_effectives_lt     G_T^eff ou G_P^eff de l'échantillon sous le seuil
#   personnes_par_cote_lt     G_P^eff d'un des deux côtés (rôles) sous le seuil
#   effectif_lt               effectif minimum de la ligne (même unité) sous le seuil
ENGINE = {
    "L01.refus.1": {"kind": "valeur_0_ou_1"},
    "L01.refus.2": {"kind": "grappes_effectives_lt", "seuil": 5},
    "L02.refus.1": {"kind": "effectif_lt", "seuil": 15},
    "L05.refus.1": {"kind": "personnes_par_cote_lt", "seuil": 5},
    "L08.refus.1": {"kind": "effectif_lt", "seuil": 5},
    "L13.refus.2": {"kind": "effectif_lt", "seuil": 5},
    "L15.refus.1": {"kind": "effectif_lt", "seuil": 10},
    "L19.refus.1": {"kind": "effectif_lt", "seuil": 4},
}

DIVERSITY_EXPLICIT = ("defaut", "tournois", "personnes", "renvoi")          # décision A4


def build_grid(export):
    header, rows = export["header"], export["rows"]
    if len(rows) != 22 or any(len(r) != 7 for r in rows):
        raise ValueError("l'export de la grille doit compter 22 lignes de 7 colonnes")
    out_rows = []
    for n, r in enumerate(rows, 1):
        label, unit, refus, mn, lg, dv, rem = r
        it = INTERP[n]
        status = "controle" if it["id"] is None else ("exploratoire" if rem.startswith("Exploratoire") else "publiable")
        conds = []
        if refus not in ("—", "") and it.get("refusal_ref") is None:
            for k, part in enumerate([p.strip() for p in refus.split(" ; ")], 1):
                code = f"L{n:02d}.refus.{k}"
                conds.append({"code": code, "texte": part, "effet": "refus",
                              "evaluation": ENGINE.get(code, {"kind": "module"})})
        if it.get("remark_effect"):
            conds.append({"code": f"L{n:02d}.remarque", "texte": rem.split(" ; ")[0], "effet": it["remark_effect"],
                          "evaluation": {"kind": "module"}})
        out_rows.append({
            "n": n, "label": label, "id": it["id"], "status": status,
            "texte": {"unite": unit, "refus_si": refus, "minimums": mn, "largeur": lg, "diversite": dv, "remarques": rem},
            "minimums": it.get("minimums"), "width": it.get("width"), "diversity": it.get("diversity"),
            "concentration_25": bool(it.get("diversity")) and it["diversity"]["kind"] in DIVERSITY_EXPLICIT,
            "conditions": conds, "refusal_ref": it.get("refusal_ref"), "method_required": it.get("method_required"),
            "interpretation_en_attente": it.get("interpretation_en_attente"),
        })
    unused = set(ENGINE) - {c["code"] for r in out_rows for c in r["conditions"]}
    if unused:
        raise ValueError(f"conditions moteur sans ligne : {sorted(unused)}")
    return {"version": "grille-v1", "document": export["document"], "revision": export["revision"],
            "provisoire": "seuils provisoires C5", "export": "stats/sources/cahier-rev84-grille.json",
            "export_sha256": sha(export),
            "general": {"diversite_defaut": D, "concentration_max": "1/4", "sans_pseudonyme_max": "1/10",
                        "periode_inconnue_max": "1/10", "plafond_source_unique": "moyenne",
                        "plafond_sans_protocole": "faible", "intervalle_refus_G_eff": 5},
            "rows": out_rows}


ID_RE = re.compile(r"\b(meta|deck|arch|matchup|perf|evo)\.[a-z_]+((?:\[[^\]]*\])*)")
WL_RE = re.compile(r"^([a-z]+\.[a-z_]+)(?:\s*\((.*)\))?$")
NEVER_MAP = {"perf.card_association (C7)": {"id": "perf.card_association"},
             "comparaisons de variantes": {"categorie": "comparaisons_variantes"},
             "matchup.estimated": {"id": "matchup.estimated"},
             "espérance modélisée": {"id": "matchup.ev_modeled"},
             "résultats du Top Cut": {"id": "perf.top_cut"},
             "séries à l'intérieur d'une période": {"categorie": "series_intra_periode"},
             "taux en manches": {"id": "perf.gwr"},
             "tout indicateur anecdotique": {"niveau": "anecdotique"}}


def split_top(txt):
    out, depth, cur = [], 0, ""
    for ch in txt:
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    out.append(cur.strip().rstrip("."))
    return [x for x in out if x]


def build_registry(export, grid):
    row_of = {r["id"]: r["n"] for r in grid["rows"] if r["id"]}
    indicators, seen = [], set()
    for m in export["modules"]:
        for ln in m["lines"]:
            expl_line = ln.startswith("Indicateurs exploratoires")
            for mm in ID_RE.finditer(ln):
                full = mm.group(0)
                base = full[: len(full) - len(mm.group(2))] if mm.group(2) else full
                # statut seulement quand la ligne du cahier l'écrit ; sinon None (non précisé)
                if ln.startswith("Indicateurs publiables"):
                    st = "publiable"
                elif expl_line:
                    st = "publiable" if base == "perf.gwr" else "exploratoire"   # « perf.gwr[A] est publiable »
                elif base in ("matchup.observed", "matchup.ev_observed"):
                    st = "publiable"                       # « (publiable) », « (publiable si u ≤ 0,10) »
                elif base in ("matchup.estimated", "matchup.ev_modeled"):
                    st = "exploratoire"                    # « … et matchup.ev_modeled[A] (exploratoires) »
                else:
                    st = None
                if base in seen:
                    continue
                seen.add(base)
                indicators.append({"id": base, "forme": full, "module": m["module"], "section": m["section"],
                                   "status_module": st, "grid_row": row_of.get(base)})
    whitelists = {}
    for reader, txt in export["whitelists"]["rows"]:
        key = {"Coach": "coach", "Meta Evolution": "meta_evolution"}[reader]
        items = []
        for part in split_top(txt):
            mm = WL_RE.match(part)
            if not mm:
                raise ValueError(f"élément de liste blanche illisible : {part!r}")
            items.append({"id": mm.group(1), "condition": mm.group(2), "texte": part})
        whitelists[key] = {"lecteur": reader, "items": items}
    never = [{"texte": part, **NEVER_MAP[part]} for part in split_top(export["never"].split(" : ", 1)[1])]
    return {"version": "registre-v1", "document": export["document"], "revision": export["revision"],
            "export": "stats/sources/cahier-rev84-listes.json", "export_sha256": sha(export),
            "indicators": indicators,
            "categories": [
                {"code": "comparaisons_variantes", "texte": "comparaisons entre variantes", "module": 5,
                 "status_module": "exploratoire"},
                {"code": "series_intra_periode", "texte": "séries à l'intérieur d'une période", "module": 6,
                 "status_module": "exploratoire"}],
            "whitelists": whitelists, "never": never}


def build():
    """(texte de grille-v1.json, texte de registre-v1.json), construits depuis les exports."""
    with open(GRID_EXPORT, encoding="utf-8") as f:
        ge = json.load(f)
    with open(LISTS_EXPORT, encoding="utf-8") as f:
        le = json.load(f)
    grid = build_grid(ge)
    return dump(grid), dump(build_registry(le, grid))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    g, r = build()
    if "--check" in argv:
        ok = True
        for path, text in ((GRID_OUT, g), (REGISTRY_OUT, r)):
            with open(path, encoding="utf-8") as f:
                same = f.read() == text
            print(("identique : " if same else "DIFFÉRENT : ") + os.path.relpath(path, HERE))
            ok &= same
        return 0 if ok else 1
    for path, text in ((GRID_OUT, g), (REGISTRY_OUT, r)):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    print("écrits : grille-v1.json, registre-v1.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
