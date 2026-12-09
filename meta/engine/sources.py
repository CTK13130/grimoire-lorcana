"""Registre des sources et contrôle des conditions d'utilisation.

Règle : aucune donnée n'est importée depuis une source dont tos_status n'est pas « allowed ».
Une source au statut « unverified » ou « forbidden » est refusée, sans exception.

Champs d'une source :
  id, name, url, kind (manual | api | recap | community_site),
  tos_status (allowed | unverified | forbidden), tos_url, tos_checked_at (AAAA-MM-JJ),
  tos_notes, attribution (texte à afficher, ou null)
"""

KINDS = {"manual", "api", "recap", "community_site"}
TOS = {"allowed", "unverified", "forbidden"}


class SourceRefused(Exception):
    pass


def validate_source(s):
    errs = []
    for k in ("id", "name", "kind", "tos_status"):
        if not s.get(k):
            errs.append(f"source {s.get('id')}: champ {k} manquant")
    if s.get("kind") not in KINDS:
        errs.append(f"source {s.get('id')}: kind invalide {s.get('kind')}")
    if s.get("tos_status") not in TOS:
        errs.append(f"source {s.get('id')}: tos_status invalide {s.get('tos_status')}")
    if s.get("tos_status") == "allowed" and s.get("kind") != "manual" and not s.get("tos_checked_at"):
        errs.append(f"source {s.get('id')}: autorisée sans date de vérification des conditions")
    return errs


def require_allowed(store, source_id):
    s = store.get("sources", source_id)
    if not s:
        raise SourceRefused(f"source inconnue : {source_id} (à enregistrer dans meta/db/sources.jsonl)")
    errs = validate_source(s)
    if errs:
        raise SourceRefused("; ".join(errs))
    if s["tos_status"] != "allowed":
        raise SourceRefused(
            f"source {source_id} refusée : conditions d'utilisation « {s['tos_status']} »"
            + (f" ({s.get('tos_notes')})" if s.get("tos_notes") else ""))
    return s
