"""Table d'équivalences de pseudonymes, validée à la main (correction C4).

Deux pseudonymes ne sont jamais réunis automatiquement parce que les noms se ressemblent.
Une équivalence est créée uniquement :
  - par une décision humaine explicite (link()) ;
  - ou par une décision humaine « même joueur » sur une demande de doublon de participation
    (review.decide_entry), qui appelle link().

Enregistrement (meta/db/identity_links.jsonl) :
  id, a, b (pseudonymes), status (active | revoked), created_at, created_by, note,
  revoked_at, revoked_by, revoke_reason, history[]
Rien n'est supprimé : une équivalence révoquée reste avec son historique.

Les participations gardent toujours leur pseudonyme d'origine (player_id). L'identité commune
est calculée à la lecture (canonical()) : révoquer une équivalence n'exige aucune réécriture.
"""
import datetime
import hashlib
import re

PID = re.compile(r"^p_[0-9a-f]{16}$")


class IdentityError(ValueError):
    pass


def _today(now):
    return now or datetime.date.today().isoformat()


def link_id(a, b):
    x, y = sorted((a, b))
    return "i_" + hashlib.sha1(f"{x}|{y}".encode()).hexdigest()[:12]


def link(store, a, b, *, by, note=None, now=None):
    if not by:
        raise IdentityError("l'auteur de la décision est obligatoire")
    for p in (a, b):
        if not PID.match(p or ""):
            raise IdentityError(f"pseudonyme invalide : {p!r}")
    if a == b:
        raise IdentityError("un pseudonyme ne peut pas être lié à lui-même")
    now = _today(now)
    lid = link_id(a, b)
    old = store.get("identity_links", lid)
    x, y = sorted((a, b))
    if old and old["status"] == "active":
        return old
    if old:  # réactivation d'une équivalence révoquée : historique conservé
        old["history"].append({"event": "reactivated", "by": by, "at": now, "note": note,
                               "previous": {"revoked_at": old["revoked_at"], "revoked_by": old["revoked_by"],
                                            "revoke_reason": old["revoke_reason"]}})
        old.update(status="active", revoked_at=None, revoked_by=None, revoke_reason=None)
        return old
    return store.put("identity_links", {"id": lid, "a": x, "b": y, "status": "active", "created_at": now,
                                        "created_by": by, "note": note, "revoked_at": None, "revoked_by": None,
                                        "revoke_reason": None, "history": [{"event": "created", "by": by, "at": now}]})


def revoke(store, lid, *, by, reason, now=None):
    rec = store.get("identity_links", lid)
    if not rec:
        raise IdentityError(f"équivalence inconnue : {lid}")
    if rec["status"] != "active":
        raise IdentityError("équivalence déjà révoquée")
    if not by or not reason:
        raise IdentityError("auteur et motif obligatoires")
    now = _today(now)
    rec.update(status="revoked", revoked_at=now, revoked_by=by, revoke_reason=reason)
    rec["history"].append({"event": "revoked", "by": by, "at": now, "reason": reason})
    return rec


def resolver(store):
    """Retourne canonical(pid) : plus petit pseudonyme de la classe d'équivalence active."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for r in store.all("identity_links"):
        if r["status"] == "active":
            ra, rb = find(r["a"]), find(r["b"])
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)

    def canonical(pid):
        return find(pid) if pid else None

    return canonical
