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
print(f"module Sauvegarde ajouté ({pkg})")
print(main.read_text(encoding="utf-8"))
