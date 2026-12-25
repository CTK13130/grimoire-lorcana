# Partie native de l'APK

Le numéro de « version native » de l'APK est le nombre de commits qui ont touché ce dossier
ou les scripts qui modifient le projet Android (`add_backup_plugin.py`, `patch_bg_runner.py`,
`app_icon.py`). Quand ce numéro augmente, les téléphones affichent sur la page de chargement
« Nouvelle version de l'appli » avec un bouton pour installer la nouvelle APK.

Tout le reste (écrans, fonctions, cartes, prix) arrive sans réinstaller, par les mises à jour
instantanées.

Si tu modifies la partie Android directement dans `.github/workflows/android.yml` (versions de
Capacitor, modules npm natifs, permissions, étape « Créer le projet Android »), ajoute une ligne
ci-dessous dans le même commit, pour que les téléphones soient prévenus.

## Journal
- Mise à jour depuis l'appli (module « MiseAJour ») et numéro de version native.
