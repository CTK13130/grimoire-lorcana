# Journal des changements du Meta Engine

Chaque palier, chaque correction et chaque changement de comportement, du plus récent au plus
ancien. Numérotation : `meta/engine/version.py` et section « Versions » du README.

## 0.2.0-preview.1 — étape 1, palier A (validé le 10 décembre 2026)

Branche locale `meta-engine/etape-1`, créée depuis `e5712d4`.

- T1.0 : `version.py` (numéro, canal déduit du numéro, empreinte du code du moteur hors tests),
  commande `version`, ce journal, tableau « Avancement » du README aligné sur la numérotation
  du cahier rev 84.
- T1.1 : `stats/keys.py`, clés de personne (équivalences actives, participation sans pseudonyme
  = personne distincte), de liste (exacte et fonctionnelle), d'archétype (« non classé » à
  l'étape 1), de tournoi et de match.
- T1.2 : `stats/scope.py`, contrôle avant calcul (jeu du dossier, intégrité, table des
  périodes), périmètres (jeu, format, période, phase, BO, version des définitions), refus des
  mélanges non pondérés, refus par format si la période est inconnue pour plus de 10 % des
  données (comparaison exacte).
- Décisions validées : un dépassement des 10 % de période inconnue dans une seule unité
  (participations ou matchs) refuse tout le format, tous BO et toutes phases confondus ; le
  contrôle propre aux listes viendra au palier B, sans mélanger les unités.
- Aucun changement de comportement des modules existants. Fichiers existants modifiés :
  `cli.py` (commande `version`), `README.md`.

## Avant l'étape 1 (branche `meta-engine/lot-2`, commits locaux)

- `e5712d4` — annulation des fusions (statut d'avant restauré, demande rouverte) et rejet des
  imports erronés.
- `2acd0b6` — sécurisation des imports et des fusions (intégrité avant / après, contestations
  de structure, BO1 / BO3).
- `284e877` — étape 0 : jeux de données, périodes, BO1 / BO3, nuls, rondes, `lme-import/2`.
