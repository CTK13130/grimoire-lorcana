#!/usr/bin/env python3
"""Ajoute les modules natifs de Grimoire au projet Capacitor.

Usage : python3 .github/scripts/add_backup_plugin.py android
- Copie chaque .github/android/*Plugin.java à côté de MainActivity et l'enregistre au démarrage :
  « Sauvegarde » (sélecteur de fichiers Android → Drive…) et « MiseAJour » (nouvelle APK installée
  depuis l'appli, sans navigateur).
- Déclare ce dont ils ont besoin dans le manifeste (visibilité de Drive, installation d'APK).
"""
import re, sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else "android")
srcdir = Path(__file__).resolve().parents[1] / "android"
plugins = sorted(srcdir.glob("*Plugin.java"))
mains = list((root / "app/src/main/java").rglob("MainActivity.java"))
if len(mains) != 1:
    sys.exit(f"MainActivity.java introuvable ou en double : {mains}")
main = mains[0]
txt = main.read_text(encoding="utf-8")
pkg = re.search(r"^package\s+([\w.]+);", txt, re.M).group(1)
for src in plugins:
    (main.parent / src.name).write_text(src.read_text(encoding="utf-8").replace("__PKG__", pkg), encoding="utf-8")

regs = "".join(f"        registerPlugin({p.stem}.class);\n" for p in plugins)
if "registerPlugin(" not in txt:
    hook = ("\n    @Override\n    public void onCreate(android.os.Bundle savedInstanceState) {\n"
            + regs + "        super.onCreate(savedInstanceState);\n    }\n")
    m = re.search(r"class\s+MainActivity\s+extends\s+BridgeActivity\s*\{", txt)
    if not m:
        sys.exit("déclaration de MainActivity non reconnue")
    rest = txt[m.end():]
    if "onCreate(" in rest:
        sys.exit("MainActivity a déjà un onCreate : à adapter à la main")
    txt = txt[:m.end()] + hook + rest.lstrip()
    main.write_text(txt, encoding="utf-8")

man = root / "app/src/main/AndroidManifest.xml"
mx = man.read_text(encoding="utf-8")
# Android 11+ : sans déclaration, l'appli peut « perdre de vue » Google Drive après un redémarrage
# (erreur « No content provider » à l'écriture). On déclare Drive et tous les services de fichiers.
QUERIES = (
    '        <provider android:authorities="com.google.android.apps.docs.storage" />\n'
    '        <package android:name="com.google.android.apps.docs" />\n'
    '        <intent>\n            <action android:name="android.content.action.DOCUMENTS_PROVIDER" />\n        </intent>\n'
)
if "com.google.android.apps.docs.storage" not in mx:
    if "<queries>" in mx:
        mx = mx.replace("<queries>", "<queries>\n" + QUERIES, 1)
    else:
        mx = mx.replace("</manifest>", "    <queries>\n" + QUERIES + "    </queries>\n</manifest>", 1)
# mise à jour depuis l'appli : Android demande une fois l'autorisation « Installer des applis inconnues »
if "android.permission.REQUEST_INSTALL_PACKAGES" not in mx:
    mx = mx.replace("</manifest>", '    <uses-permission android:name="android.permission.REQUEST_INSTALL_PACKAGES" />\n</manifest>', 1)
if "androidx.core.content.FileProvider" not in mx:
    sys.exit("FileProvider de Capacitor absent du manifeste : la mise à jour depuis l'appli ne pourrait pas s'installer")
man.write_text(mx, encoding="utf-8")

# l'APK téléchargée est rangée dans le cache de l'appli : le FileProvider doit le partager
fp = root / "app/src/main/res/xml/file_paths.xml"
if fp.exists():
    x = fp.read_text(encoding="utf-8")
    if "<cache-path" not in x:
        fp.write_text(x.replace("</paths>", '    <cache-path name="maj" path="maj/" />\n</paths>', 1), encoding="utf-8")
else:
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_text('<?xml version="1.0" encoding="utf-8"?>\n<paths xmlns:android="http://schemas.android.com/apk/res/android">\n'
                  '    <cache-path name="maj" path="maj/" />\n</paths>\n', encoding="utf-8")

mx = man.read_text(encoding="utf-8")
print("visibilité Drive déclarée :", "com.google.android.apps.docs.storage" in mx)
print("installation d'APK autorisée :", "REQUEST_INSTALL_PACKAGES" in mx)
print("partage du cache :", fp.read_text(encoding="utf-8"))
print(f"modules natifs ajoutés ({pkg}) :", ", ".join(p.stem for p in plugins))
print(main.read_text(encoding="utf-8"))
