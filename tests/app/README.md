# Contrôle qualité de l'appli

`run_checks.py` ouvre l'appli dans un vrai navigateur (Chromium) et vérifie automatiquement :

| Contrôle | Ce qui est vérifié |
|---|---|
| Code | syntaxe de chaque script, blocs de données, identifiants HTML uniques, poids du fichier |
| Écrans | chaque onglet en 360 px et 412 px, thème clair et sombre : aucune erreur, rien qui déborde de l'écran, aucun bouton trop petit pour le doigt |
| Performance | premier affichage en moins de 3 s sur un téléphone moyen simulé |
| Mise à jour ciblée | l'écran mis à jour est identique à une reconstruction complète |
| Fiche carte | ouverture, +/−, carte suivante, page de fond figée, position conservée |
| Données | reprise de l'ancien format, enregistrement malgré une mémoire de secours pleine |
| Mises à jour | retour automatique si une version ne démarre pas, seules les versions validées sont téléchargées |
| Import CSV | promos (8/P1…), variantes (4a…), réparation d'un ancien import |
| Images | repli des promos, chiots 4a–4e, nouvelles tentatives sur réseau instable |
| Scan | boutons alignés et de même taille, bulle, validation oui/non |

Sur GitHub (`.github/workflows/app-qa.yml`), le contrôle tourne à chaque modification de `www/`.
**Si tout passe**, la version est publiée sur la branche `ota` : c'est la seule que les téléphones installent.
**Sinon**, les téléphones restent sur la dernière version validée et le rapport (avec captures d'écran) est dans l'onglet *Actions*.

En local : `python tests/app/run_checks.py --data <dossier branche data> --out /tmp/qa`
