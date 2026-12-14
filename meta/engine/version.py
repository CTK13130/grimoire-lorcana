"""Version du moteur (étape 1, T1.0).

Numéro : MAJEUR.MINEUR.CORRECTIF, suivi d'un suffixe qui dit le canal :
  0.2.0-dev         développement en cours (canal dev)
  0.2.0-preview.N   N-ième version remise pour essai (canal preview)
  0.2.0             version stable, fusionnée dans main après validation (canal stable)
Le MINEUR change à chaque étape du cahier des charges, le CORRECTIF à chaque correction d'une
version stable. Le canal est déduit du numéro : les deux ne peuvent pas se contredire.

Empreinte du code : SHA-256 des fichiers Python du moteur (meta/engine), tests exclus, lus dans
l'ordre de leur chemin relatif. Deux copies du moteur de même empreinte calculent la même chose ;
toute modification d'un fichier Python du moteur change l'empreinte. Chaque sortie du moteur
porte le numéro, le canal et l'empreinte (traçabilité, reproductibilité).
"""
import hashlib
import os
import re

ENGINE_VERSION = "0.2.0-preview.3"

VERSION_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(dev|preview\.([1-9]\d*)))?$")
ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
EXCLUDED_DIRS = ("tests", "__pycache__")


class VersionError(ValueError):
    pass


def channel(version=ENGINE_VERSION):
    """dev | preview | stable, déduit du numéro ; VersionError si le numéro est mal formé."""
    m = VERSION_RE.match(version or "")
    if not m:
        raise VersionError(f"numéro de version invalide : {version!r} (attendu 0.2.0, 0.2.0-dev ou 0.2.0-preview.1)")
    suffix = m.group(4)
    if suffix is None:
        return "stable"
    return "dev" if suffix == "dev" else "preview"


def code_files(root=ENGINE_DIR):
    """Chemins relatifs (séparateur « / ») des fichiers Python du moteur, tests exclus, triés."""
    out = []
    for dp, dn, fn in os.walk(root):
        dn[:] = sorted(d for d in dn if d not in EXCLUDED_DIRS)
        for f in fn:
            if f.endswith(".py"):
                out.append(os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/"))
    return sorted(out)


def code_fingerprint(root=ENGINE_DIR):
    """SHA-256 des fichiers Python du moteur : chemin relatif et contenu de chacun, dans l'ordre."""
    h = hashlib.sha256()
    for rel in code_files(root):
        with open(os.path.join(root, *rel.split("/")), "rb") as f:
            data = f.read()
        h.update(rel.encode("utf-8") + b"\0" + str(len(data)).encode() + b"\0" + data)
    return h.hexdigest()


def info(root=ENGINE_DIR):
    """{"version", "channel", "code_sha256", "files"} : ce que chaque sortie du moteur doit porter."""
    return {"version": ENGINE_VERSION, "channel": channel(ENGINE_VERSION),
            "code_sha256": code_fingerprint(root), "files": len(code_files(root))}
