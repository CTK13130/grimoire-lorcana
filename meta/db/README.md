# meta/db — données brutes du Lorcana Meta Engine

Source de vérité du moteur : uniquement des données importées, jamais de statistiques.
Une table par fichier `.jsonl`, une ligne par enregistrement, triée par `id`.
L'historique complet est celui de Git. Ne pas modifier à la main, sauf `sources.jsonl`
(statut des conditions d'utilisation, après vérification) et `periods.jsonl` (périodes de méta,
uniquement à partir de pages officielles vérifiées ; livrée vide).

`_dataset.json` déclare ce dossier comme jeu `real` : seules des données réelles y entrent.
Données de test, de simulation et de référence n'y sont jamais écrites.

Schéma et règles : voir `meta/engine/README.md`.
