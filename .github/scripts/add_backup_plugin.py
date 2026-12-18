#!/usr/bin/env python3
"""Ajoute le module natif « Sauvegarde » (sélecteur de fichiers Android) au projet Capacitor.

Usage : python3 .github/scripts/add_backup_plugin.py android
Copie .github/android/SauvegardePlugin.java à côté de MainActivity et l'enregistre au démarrage.
"""
import re, sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else "android")
src = Path(__file__).resolve().parents[1] / "android" / "SauvegardePlugin.java"
mains = list((root / "app/src/main/java").rglob("MainActivity.java"))
if len(mains) != 1:
    sys.exit(f"MainActivity.java introuvable ou en double : {mains}")
main = mains[0]
txt = main.read_text(encoding="utf-8")
pkg = re.search(r"^package\s+([\w.]+);", txt, re.M).group(1)
(main.parent / "SauvegardePlugin.java").write_text(src.read_text(encoding="utf-8").replace("__PKG__", pkg), encoding="utf-8")

if "registerPlugin(SauvegardePlugin.class)" not in txt:
    hook = ("\n    @Override\n    public void onCreate(android.os.Bundle savedInstanceState) {\n"
            "        registerPlugin(SauvegardePlugin.class);\n        super.onCreate(savedInstanceState);\n    }\n")
    m = re.search(r"class\s+MainActivity\s+extends\s+BridgeActivity\s*\{", txt)
    if not m:
        sys.exit("déclaration de MainActivity non reconnue")
    rest = txt[m.end():]
    if "onCreate(" in rest:
        sys.exit("MainActivity a déjà un onCreate : à adapter à la main")
    txt = txt[:m.end()] + hook + rest.lstrip()
    main.write_text(txt, encoding="utf-8")
# Android 11+ : sans déclaration, l'appli peut « perdre de vue » Google Drive après un redémarrage
# (erreur « No content provider » à l'écriture). On déclare Drive et tous les services de fichiers.
man = root / "app/src/main/AndroidManifest.xml"
mx = man.read_text(encoding="utf-8")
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
    man.write_text(mx, encoding="utf-8")
print("visibilité Drive déclarée :", "com.google.android.apps.docs.storage" in man.read_text(encoding="utf-8"))

print(f"module Sauvegarde ajouté ({pkg})")
print(main.read_text(encoding="utf-8"))
