"""Périmètres et dimensions d'analyse (étape 1, T1.2 ; cahier, « Dimensions d'analyse »).

Un indicateur est toujours calculé à l'intérieur d'une seule combinaison de dimensions :
  dataset              real | test | simulation (reference : lu au calcul, jamais stocké)
  format               core | infinity
  period_id            période de méta (attribuée à la lecture par periods.py)
  phase                swiss | top pour un match ; None pour une participation (sans objet)
  best_of              1 | 3 : BO du tournoi pour une participation, BO de la phase pour un match
  definitions_version  version des définitions d'archétypes (« aucune » à l'étape 1)
La source n'est pas une dimension de regroupement : elle est toujours citée, et une source
unique est signalée.

prepare(store, dataset, index=None, policy=None) fait le contrôle AVANT tout calcul, puis rend
les enregistrements comptés avec leurs clés et leur périmètre :
  - refus (PrepareRefused) si le jeu demandé n'est pas celui du dossier, si le contrôle
    d'intégrité signale une erreur, ou si la table des périodes est invalide ;
  - refus par format, enregistré sur chaque périmètre du format (motif « periode_inconnue ») si
    la période de méta est inconnue pour plus de 10 % des données du format (refus obligatoire du
    cahier). Trois unités, calculées séparément et jamais mélangées : participations, matchs et
    listes (palier B, décision A9 : seulement les listes conformes, cahier « listes : uniquement
    les listes conformes pour toute analyse de deck »). « Données » = enregistrements de l'unité
    qui seraient comptés si leur période était connue ; « inconnue » = motif no_period ou
    period_unverified. Comparaison exacte en fractions : 10 % exactement est admis, au-delà
    non ; un dépassement dans une seule unité refuse tout le format (décision du palier A) ;
  - exclusions par jeu, format et unité (décision A6) : participations et matchs avec les motifs
    de la population, listes avec les motifs de liste (no_deck, deck_incomplete,
    deck_not_conform) des participations comptées. Une exclusion à plusieurs motifs est
    comptée sous chacun d'eux.
participation_scope_id(scope) : périmètre des participations d'un indicateur (même jeu, format,
période, nombre de manches et version des définitions ; la phase est sans objet pour une
participation). C'est le dénominateur de la règle « au-delà de 10 % de participations sans
pseudonyme stable dans le périmètre » (cahier, « Population analysable ») : toutes les
participations comptées de ce périmètre, avec ou sans liste, tous archétypes et non classés
compris ; jamais les participations écartées par la population ni celles d'un autre périmètre.
mixing(scopes) rend les dimensions mélangées d'un ensemble de périmètres : tout mélange non
pondéré est refusé. Aucun regroupement pondéré n'est produit à l'étape 1.
Ce module ne modifie rien et n'écrit rien.
"""
from fractions import Fraction

from .. import periods as P
from ..dataset import require_dataset
from ..integrity import check as integrity_check
from ..population import population, summary
from .keys import NO_DEFINITIONS, PersonKeys, archetype_key, deck_key

DIMENSIONS = ("dataset", "format", "period_id", "phase", "best_of", "definitions_version")
MIXING = {"dataset": "melange_jeux", "format": "melange_formats", "period_id": "melange_periodes",
          "phase": "melange_phases", "best_of": "melange_manches", "definitions_version": "melange_definitions"}
PERIOD_REASONS = frozenset({"no_period", "period_unverified"})
UNKNOWN_PERIOD_MAX = Fraction(1, 10)       # « plus de 10 % des données » : refus au-delà
REFUSALS = {
    "periode_inconnue": "période de méta inconnue pour plus de 10 % des données du format",
    **{v: f"mélange de périmètres sans pondération déclarée ({k})" for k, v in MIXING.items()},
}


class PrepareRefused(ValueError):
    """Aucun calcul : contrôle avant calcul en échec. `problems` : liste des motifs."""

    def __init__(self, problems):
        self.problems = problems
        super().__init__("calcul refusé :\n- " + "\n- ".join(problems))


def scope_id(scope):
    """Identifiant lisible et stable d'un périmètre (ordre fixe des dimensions)."""
    return "|".join("-" if scope[d] is None else str(scope[d]) for d in DIMENSIONS)


def participation_scope_id(scope):
    """Identifiant du périmètre des participations qui correspond à un périmètre d'indicateur."""
    return scope_id(dict(scope, phase=None))


def mixing(scopes):
    """Motifs de refus pour un ensemble de périmètres : une entrée par dimension mélangée."""
    out = []
    for d in DIMENSIONS:
        if len({s[d] for s in scopes}) > 1:
            out.append(MIXING[d])
    return out


def _best_of(t, phase):
    st = (t or {}).get("structure") or {}
    return st.get("best_of_top", st.get("best_of")) if phase == "top" else st.get("best_of")


def _sources(rec):
    return sorted({s["source_id"] for s in rec.get("sources", [])})


def _period_only(reasons):
    return set(reasons) <= PERIOD_REASONS


def _unknown_period_shares(store, statuses, table, entry_statuses=None):
    """{format: (inconnues, total)} parmi les enregistrements qui seraient comptés si leur
    période était connue (motifs d'exclusion ⊆ {no_period, period_unverified}). Pour un match,
    « une des participations est écartée » ne compte pas si ses participations ne sont écartées
    que pour la période."""
    out = {}
    for rid, st in statuses.items():
        reasons = set(st["reasons"])
        if table == "matches" and "entry_excluded" in reasons:
            m = store.get("matches", rid)
            sides = [m["entry_a"]] + ([m["entry_b"]] if m.get("entry_b") else [])
            if all(_period_only(entry_statuses[x]["reasons"]) for x in sides):
                reasons.discard("entry_excluded")
        if not reasons <= PERIOD_REASONS:
            continue
        rec = store.get(table, rid)
        t = store.get("tournaments", rec["tournament_id"])
        fmt = t.get("format")
        if fmt not in P.FORMATS:
            continue
        unk, tot = out.get(fmt, (0, 0))
        out[fmt] = (unk + (1 if reasons else 0), tot + 1)
    return out


def _excluded_by_format(store, pop):
    """{format: {"entries": {motif: n}, "matches": {motif: n}, "lists": {motif: n}}} (décision A6)."""
    out = {}

    def add(fmt, unit, reasons):
        d = out.setdefault(fmt, {"entries": {}, "matches": {}, "lists": {}})[unit]
        for r in reasons:
            d[r] = d.get(r, 0) + 1

    for unit, table in (("entries", "entries"), ("matches", "matches")):
        for rid, st in pop[unit].items():
            fmt = (store.get("tournaments", store.get(table, rid)["tournament_id"]) or {}).get("format") or "inconnu"
            if not st["counted"]:
                add(fmt, unit, st["reasons"])
            elif unit == "entries" and st["deck_reasons"]:
                add(fmt, "lists", st["deck_reasons"])
    return {f: {u: dict(sorted(v.items())) for u, v in d.items()} for f, d in sorted(out.items())}


def prepare(store, dataset, *, index=None, policy=None):
    """Contrôle avant calcul, population, clés et périmètres. Ne modifie rien."""
    try:
        require_dataset(store, dataset)
    except ValueError as e:
        raise PrepareRefused([f"jeu de données : {e}"])
    problems = [f"intégrité : {e}" for e in integrity_check(store, index)]
    try:
        P.table(store)
    except P.PeriodTableError as e:
        problems.append(f"périodes : {e}")
    if problems:
        raise PrepareRefused(problems)
    pop = population(store, policy, dataset=dataset)
    tinfo = P.assignments(store)
    persons = PersonKeys(store)

    refused = {}                                           # format -> détail du refus
    conform = {k: v for k, v in pop["entries"].items() if not v["deck_reasons"]}   # listes conformes (A9)
    for unit, table, statuses in (("entries", "entries", pop["entries"]), ("matches", "matches", pop["matches"]),
                                  ("lists", "entries", conform)):
        shares = _unknown_period_shares(store, statuses, table, pop["entries"])
        for fmt, (unk, tot) in sorted(shares.items()):
            if tot and Fraction(unk, tot) > UNKNOWN_PERIOD_MAX:
                refused.setdefault(fmt, {"motif": "periode_inconnue", "detail": {}})["detail"][unit] = \
                    {"inconnues": unk, "total": tot}

    entries, matches, scopes = {}, {}, {}

    def register(scope, kind, rec, tid):
        sid = scope_id(scope)
        s = scopes.setdefault(sid, {"scope": scope, "entries": 0, "matches": 0, "lists": 0, "anonymous": 0,
                                    "tournaments": set(), "sources": set(), "refusals": []})
        s[kind] += 1
        if kind == "entries" and pop["entries"][rec["id"]]["deck_usable"]:
            s["lists"] += 1
        if kind == "entries" and not rec.get("player_id"):
            s["anonymous"] += 1                            # participation sans pseudonyme stable
        s["tournaments"].add(tid)
        s["sources"].update(_sources(rec))
        return sid

    for eid, st in sorted(pop["entries"].items()):
        if not st["counted"]:
            continue
        e = store.get("entries", eid)
        t = store.get("tournaments", e["tournament_id"])
        scope = {"dataset": dataset, "format": t["format"], "period_id": tinfo[t["id"]][0], "phase": None,
                 "best_of": _best_of(t, None), "definitions_version": NO_DEFINITIONS}
        person, anonymous = persons.of_entry(e)
        entries[eid] = {"tournament": t["id"], "person": person, "anonymous": anonymous,
                        "deck": deck_key(store, e), "archetype": archetype_key(e),
                        "deck_usable": st["deck_usable"], "sources": _sources(e),
                        "scope": register(scope, "entries", e, t["id"])}
    for mid, st in sorted(pop["matches"].items()):
        if not st["counted"]:
            continue
        m = store.get("matches", mid)
        t = store.get("tournaments", m["tournament_id"])
        scope = {"dataset": dataset, "format": t["format"], "period_id": tinfo[t["id"]][0], "phase": m.get("phase"),
                 "best_of": _best_of(t, m.get("phase")), "definitions_version": NO_DEFINITIONS}
        sides = [m["entry_a"]] + ([m["entry_b"]] if m.get("entry_b") else [])
        matches[mid] = {"tournament": t["id"], "entries": sides,
                        "persons": [entries[x]["person"] for x in sides], "flags": st["flags"],
                        "sources": _sources(m), "scope": register(scope, "matches", m, t["id"])}

    out_scopes = {}
    for sid, s in sorted(scopes.items()):
        fmt_refusal = refused.get(s["scope"]["format"])
        out_scopes[sid] = {"scope": s["scope"], "entries": s["entries"], "matches": s["matches"], "lists": s["lists"],
                           "anonymous": s["anonymous"],
                           "tournaments": len(s["tournaments"]), "sources": sorted(s["sources"]),
                           "single_source": len(s["sources"]) == 1,
                           "refusals": [fmt_refusal["motif"]] if fmt_refusal else []}
    return {"dataset": dataset, "policy": pop["policy"], "scopes": out_scopes, "entries": entries,
            "excluded": _excluded_by_format(store, pop),
            "matches": matches, "refused_formats": refused, "population": summary(pop)}
