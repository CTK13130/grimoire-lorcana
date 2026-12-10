# Journal des changements du Meta Engine

Chaque palier, chaque correction et chaque changement de comportement, du plus récent au plus
ancien. Numérotation : `meta/engine/version.py` et section « Versions » du README.

## 0.2.0-preview.2 — étape 1, palier B (validé le 10 décembre 2026)

Branche locale `meta-engine/etape-1`, après `67718a9` (palier A).

- B1 : `stats/indicator.py`, format commun d'un indicateur et d'un refus, validation, contrôle du
  mot « garanti » (A7, P3), absence de clé de personne (A5).
- B2 : `stats/sample.py`, échantillon, G^eff en fractions exactes, part de la première personne,
  listes et part sans pseudonyme (A5).
- B3 : `stats/scope.py`, contrôle des 10 % sur les listes conformes (A9), exclusions par jeu,
  format et unité (A6), effectif `lists` par périmètre.
- B4 : `stats/grid.py`, `stats/grille-v1.json`, export figé `stats/sources/cahier-rev84-grille.json`.
- B5 : `stats/reliability.py`, ordre de priorité P1, anecdotique (A1, A3, P2), règle des 25 %
  (A4), méthode non disponible (A8), plafonds, destination.
- B6, B7 : `stats/registry.py`, `stats/registre-v1.json`, `stats/whitelist.py`, export figé
  `stats/sources/cahier-rev84-listes.json`.
- Changements de comportement : `prepare()` rend aussi `excluded` et l'effectif `lists` ; un
  format peut désormais être refusé pour les seules listes.
- Corrections demandées le 10 décembre :
  1. `perf.pilot_level` : complément obligatoire de `perf.wr`, jamais autorisé ; `select()` rend
     `autorises`, `complements`, `refus` ; motif de lecture `complement_obligatoire_absent`.
  2. Toutes les conditions « Refus si » évaluées avant classement (8 par le moteur, les autres
     par le module, réponse vrai / faux / non calculable) ; nouveau motif `condition_non_calculable`.
  3. Ligne 20 : refus `regle_non_validee` tant que l'interprétation n'est pas validée.
  4. `reliability` = `{level, criteria}` avec `determinant` ; statut de couverture sur le critère
     « largeur » ; mention « Couverture non démontrée ».
  5. Part sans pseudonyme sur le périmètre des participations (`participations_perimetre`) ;
     part inconnue : refus `condition_non_calculable`.
  6. Contrôle « données non réelles » au palier C, test déjà présent.
  7. `stats/build.py` et `stats/sources/` dans le dépôt ; test de reproductibilité.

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
