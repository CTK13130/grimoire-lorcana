"""Périodes de méta (étape 0, décision C9).

Table `periods` (meta/db/periods.jsonl), modifiée à la main comme sources.jsonl, uniquement à
partir de pages officielles vérifiées. Elle est livrée vide : aucune date n'est inventée.

Deux sortes de lignes :

  période (kind = chapter_release | ban | rotation | other)
    champs obligatoires : id, format (core | infinity), start (AAAA-MM-JJ), kind, label,
    source_url (https), source_checked_at (AAAA-MM-JJ), checked_by ; facultatif : note.
    Deux périodes d'un même format ne peuvent pas commencer le même jour.

  limite de vérification (kind = coverage), au plus une par format
    champs obligatoires : id, format, kind, verified_until (AAAA-MM-JJ), source_url (https),
    source_checked_at (AAAA-MM-JJ, pas antérieure à verified_until), checked_by ; facultatif : note.
    verified_until est la dernière date jusqu'à laquelle les sorties et interdictions officielles
    du format ont été vérifiées.

Contrôles communs : checked_by est un nom d'au moins deux caractères, sans espaces en début ou en
fin ; source_checked_at et verified_until ne peuvent pas être postérieurs à la date du contrôle
(une vérification ne peut pas avoir eu lieu dans le futur). L'historique Git de la table donne en
plus l'auteur et la date de chaque modification.

Attribution calculée à la lecture (rien n'est écrit dans les tournois ; modifier la table ou la
limite ne réécrit aucun enregistrement). Pour un tournoi de date d :
  - format « other »                                   -> exclu, motif format_other ;
  - d antérieure à la première période du format        -> exclu, motif no_period ;
  - d postérieure à verified_until                      -> exclu, motif period_unverified ;
  - sans verified_until pour le format, d égale ou postérieure au début de la dernière période
    -> exclu, motif period_unverified (rien ne dit qu'aucune sortie n'a eu lieu depuis) ;
  - sinon : la période dont le début est le plus récent sans dépasser d (le jour de sortie
    appartient à la nouvelle période).
Un tournoi n'est donc jamais rangé d'office dans la dernière période connue. Une table invalide
n'est jamais utilisée à moitié : table() lève PeriodTableError.
"""
import datetime

FORMATS = ("core", "infinity")
KINDS = ("chapter_release", "ban", "rotation", "other")
COVERAGE = "coverage"
REQUIRED = ("id", "format", "start", "kind", "label", "source_url", "source_checked_at", "checked_by")
REQUIRED_COVERAGE = ("id", "format", "kind", "verified_until", "source_url", "source_checked_at", "checked_by")


class PeriodTableError(ValueError):
    pass


def _iso(v):
    try:
        return isinstance(v, str) and datetime.date.fromisoformat(v).isoformat() == v
    except (TypeError, ValueError):
        return False


def _today(today):
    return today or datetime.date.today().isoformat()


def _common(p, required, today):
    errs = []
    pid = p.get("id")
    for k in required:
        v = p.get(k)
        if v is None or (isinstance(v, str) and not v.strip()):
            errs.append(f"période {pid} : champ {k} manquant")
    if p.get("format") and p["format"] not in FORMATS:
        errs.append(f"période {pid} : format invalide {p['format']!r}")
    cb = p.get("checked_by")
    if cb is not None and not isinstance(cb, str):
        errs.append(f"période {pid} : checked_by doit être un nom (texte)")
    elif isinstance(cb, str) and cb.strip():
        if cb != cb.strip():
            errs.append(f"période {pid} : checked_by avec des espaces en début ou en fin")
        if len(cb.strip()) < 2:
            errs.append(f"période {pid} : checked_by trop court (au moins deux caractères)")
    if p.get("source_url") and not (isinstance(p["source_url"], str) and p["source_url"].startswith("https://")
                                    and len(p["source_url"]) > len("https://")):
        errs.append(f"période {pid} : source_url doit être une adresse https")
    if p.get("source_checked_at") and not _iso(p["source_checked_at"]):
        errs.append(f"période {pid} : source_checked_at invalide {p['source_checked_at']!r} (AAAA-MM-JJ attendu)")
    elif p.get("source_checked_at") and p["source_checked_at"] > _today(today):
        errs.append(f"période {pid} : source_checked_at dans le futur ({p['source_checked_at']})")
    return errs


def validate_period(p, today=None):
    """Erreurs d'une ligne de la table (période ou limite de vérification).
    `today` (AAAA-MM-JJ) : date du contrôle, par défaut aujourd'hui."""
    pid = p.get("id")
    if p.get("kind") == COVERAGE:
        errs = _common(p, REQUIRED_COVERAGE, today)
        if "start" in p:
            errs.append(f"période {pid} : une limite de vérification n'a pas de start")
        vu = p.get("verified_until")
        if vu and not _iso(vu):
            errs.append(f"période {pid} : verified_until invalide {vu!r} (AAAA-MM-JJ attendu)")
        elif vu and _iso(p.get("source_checked_at")) and vu > p["source_checked_at"]:
            errs.append(f"période {pid} : verified_until postérieure à la date de vérification")
        elif vu and vu > _today(today):
            errs.append(f"période {pid} : verified_until dans le futur ({vu})")
        return errs
    errs = _common(p, REQUIRED, today)
    if p.get("kind") and p["kind"] not in KINDS:
        errs.append(f"période {pid} : kind invalide {p['kind']!r}")
    if "verified_until" in p:
        errs.append(f"période {pid} : verified_until n'est admis que sur une ligne kind = coverage")
    if p.get("start") and not _iso(p["start"]):
        errs.append(f"période {pid} : start invalide {p['start']!r} (AAAA-MM-JJ attendu)")
    return errs


def validate_table(store, today=None):
    errs = []
    seen, cov = {}, {}
    for p in store.all("periods"):
        errs += validate_period(p, today)
        if p.get("kind") == COVERAGE:
            if p.get("format") in cov:
                errs.append(f"période {p.get('id')} : deuxième limite de vérification pour {p.get('format')} "
                            f"(déjà {cov[p.get('format')]})")
            cov[p.get("format")] = p.get("id")
            continue
        k = (p.get("format"), p.get("start"))
        if k in seen:
            errs.append(f"période {p.get('id')} : même format et même début que {seen[k]}")
        seen[k] = p.get("id")
    return errs


def table(store):
    """{format: {"periods": [périodes triées par début], "verified_until": date ou None}}.
    Lève PeriodTableError si la table est invalide."""
    errs = validate_table(store)
    if errs:
        raise PeriodTableError("table des périodes invalide : " + "; ".join(errs))
    out = {f: {"periods": [], "verified_until": None} for f in FORMATS}
    for p in store.all("periods"):
        if p["kind"] == COVERAGE:
            out[p["format"]]["verified_until"] = p["verified_until"]
        else:
            out[p["format"]]["periods"].append(p)
    for f in out:
        out[f]["periods"].sort(key=lambda p: p["start"])
    return out


def period_of(tournament, tbl):
    """(period_id, None) ou (None, motif) pour un tournoi, d'après la table rendue par table()."""
    fmt = tournament.get("format")
    if fmt not in FORMATS:
        return None, "format_other"
    date = tournament.get("date")
    if not _iso(date):
        return None, "no_period"
    ps, vu = tbl[fmt]["periods"], tbl[fmt]["verified_until"]
    found = None
    for p in ps:
        if p["start"] <= date:
            found = p
        else:
            break
    if found is None:
        return None, "no_period"
    if vu is not None:
        if date > vu:
            return None, "period_unverified"
    elif found is ps[-1]:
        return None, "period_unverified"     # aucune limite : la dernière période n'est pas bornée
    return found["id"], None


def assignments(store):
    """{tournament_id: (period_id, motif)} pour tous les tournois."""
    tbl = table(store)
    return {t["id"]: period_of(t, tbl) for t in store.all("tournaments")}
