"""Échantillon d'un indicateur et effectifs efficaces (étape 1, palier B, tâche B2).

Cahier rev 84, « Formules statistiques », paragraphe « Intervalle » :
    G^eff = (Σ_g m_g)² / Σ_g m_g²
où m_g est le nombre d'observations de la grappe g. Calcul en fractions exactes, sans arrondi.
  - G_T^eff : grappes = tournois ;
  - G_P^eff : grappes = personnes, calculé PAR RÔLE (cahier : « min(pilotes de A, adversaires),
    chacun compté en matchs dans ce rôle » ; matchup : « min(pilotes de A, pilotes de B) » ;
    participation ou liste : une seule valeur sur les personnes). Le rôle est fourni par
    l'appelant ; G_P^eff de l'échantillon = le plus petit des rôles.
  - part de la première personne : plus grande valeur de m_g / Σ m_g dans le rôle étudié ; avec
    plusieurs rôles, la plus grande des parts (règle des 25 %, C4).
  - personne : clé du palier A ; une participation sans pseudonyme est une personne à elle seule.
Décision A5 (10 décembre) : l'échantillon porte aussi le nombre de listes conformes et la part
de participations sans pseudonyme. Cette part suit une définition unique, celle du cahier
(« Population analysable » : « au-delà de 10 % de participations sans pseudonyme stable dans le
périmètre ») : numérateur et dénominateur sont pris sur TOUTES les participations comptées du
périmètre de l'indicateur (scope.participation_scope_id : même jeu, format, période, nombre de
manches et version des définitions), avec ou sans liste, tous archétypes et non classés compris.
Sont exclues : les participations écartées par la population (non comptées) et celles des autres
périmètres. Si les observations relèvent de plusieurs périmètres, ou si le périmètre des
participations n'existe pas, la part n'est pas calculable (None).
Aucune clé de personne, aucun pseudonyme ni aucun nom ne sort de ce module : seulement des
effectifs et des parts. Les fractions sont écrites « p/q » (ou « n » si entières).
"""
from collections import Counter
from fractions import Fraction

from .scope import participation_scope_id

UNITS = ("matchs", "participations", "listes")


class SampleError(ValueError):
    pass


def g_eff(counts):
    """(Σ m)² / Σ m², en fraction exacte ; None si aucune observation."""
    m = [int(c) for c in counts if c]
    if any(c < 0 for c in m):
        raise SampleError("effectif négatif")
    q = sum(c * c for c in m)
    return Fraction(sum(m) ** 2, q) if q else None


def top_share(counts):
    """Part de la plus grande grappe : max m_g / Σ m_g ; None si aucune observation."""
    m = [int(c) for c in counts if c]
    return Fraction(max(m), sum(m)) if m else None


def fstr(f):
    """Écriture exacte et stable d'une fraction : « p/q », « n », ou None."""
    if f is None:
        return None
    f = Fraction(f)
    return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"


def parse(s):
    return None if s is None else Fraction(s)


def build(prep, *, unit, observations, roles=None):
    """Échantillon d'un ensemble d'observations comptées par le socle (sortie de scope.prepare).

    unit          « matchs », « participations » ou « listes » (unité de l'estimateur) ;
    observations  identifiants de matchs (unité matchs) ou de participations (autres unités),
                  tous comptés par prepare ; pour « listes », seulement des listes conformes ;
    roles         {rôle: [clé de personne pour chaque observation du rôle]} ; par défaut, pour
                  participations et listes, un seul rôle « personnes ». Obligatoire pour les matchs
                  (pilotes et adversaires, ou pilotes de A et de B, selon l'indicateur).
    """
    if unit not in UNITS:
        raise SampleError(f"unité inconnue : {unit!r}")
    obs = list(observations)
    if len(set(obs)) != len(obs):
        raise SampleError("observation répétée")
    if unit == "matchs":
        missing = [o for o in obs if o not in prep["matches"]]
        recs = [prep["matches"][o] for o in obs if o in prep["matches"]]
        entry_ids = sorted({e for r in recs for e in r["entries"]})
        if roles is None:
            raise SampleError("les rôles sont obligatoires pour une unité « matchs »")
    else:
        missing = [o for o in obs if o not in prep["entries"]]
        recs = [prep["entries"][o] for o in obs if o in prep["entries"]]
        entry_ids = sorted(obs)
        if unit == "listes" and any(not r["deck_usable"] for r in recs):
            raise SampleError("une observation « listes » n'a pas de liste conforme")
        if roles is None:
            roles = {"personnes": [r["person"] for r in recs]}
    if missing:
        raise SampleError(f"observations non comptées par le socle : {', '.join(sorted(missing)[:5])}")
    ents = [prep["entries"][e] for e in entry_ids]
    by_t = Counter(r["tournament"] for r in recs)
    g_p = {}
    shares = []
    for role, keys in sorted(roles.items()):
        c = Counter(keys)
        g_p[role] = g_eff(c.values())
        shares.append(top_share(c.values()))
    g_p_min = min((g for g in g_p.values() if g is not None), default=None) if all(
        g is not None for g in g_p.values()) else None
    obs_scopes = {r["scope"] for r in recs}
    pscope = None
    if len(obs_scopes) == 1:
        pscope = prep["scopes"].get(participation_scope_id(prep["scopes"][obs_scopes.pop()]["scope"]))
    anon = pscope["anonymous"] if pscope else None
    total = pscope["entries"] if pscope else None
    return {
        "unite": unit,
        "observations": len(obs),
        "matchs": len(recs) if unit == "matchs" else None,
        "participations": len(ents),
        "listes": sum(1 for e in ents if e["deck_usable"]),
        "tournois": len(by_t),
        "personnes_distinctes": len({e["person"] for e in ents}),
        "G_T_eff": fstr(g_eff(by_t.values())),
        "G_P_eff": fstr(g_p_min),
        "G_P_eff_par_role": {k: fstr(v) for k, v in g_p.items()},
        "part_premiere_personne": fstr(max((s for s in shares if s is not None), default=None)),
        "participations_perimetre": total,
        "sans_pseudonyme": anon,
        "part_sans_pseudonyme": fstr(Fraction(anon, total)) if total else None,
    }
