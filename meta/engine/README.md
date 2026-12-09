# Lorcana Meta Engine

Moteur indépendant qui construit la base de connaissances compétitives du Coach Lorcana.
Il ne modifie ni la base de cartes, ni l'interface de l'appli.

```
meta/
  db/                 données brutes (source de vérité, historisées par Git)
  engine/             moteur (Python 3.10+, bibliothèque standard uniquement)
    tests/            tests automatisés + extraits de la base de cartes
meta-stats.json       statistiques générées, entièrement reconstructibles (étape 2)
```

## Avancement

| Étape | Contenu | État |
|---|---|---|
| 1 | Stockage, sources, cartes, pseudonymisation, import, doublons, matchs | **fait, à valider** |
| 2 | Calculs statistiques, fiabilité, traçabilité, génération de `meta-stats.json` | à faire |
| 3 | Identification des archétypes (signatures, regroupement, corrections manuelles) | à faire |
| 4 | Connecteurs vers les sources (après vérification de leurs conditions) | à faire |
| 5 | Points de connexion avec le Coach Lorcana | à faire |

## Principes

- **Données brutes et statistiques séparées.** `meta/db/` ne contient que ce qui a été importé.
  `meta-stats.json` sera recalculé entièrement à partir de `meta/db/` et de la base de cartes.
- **Base de cartes en lecture seule.** Les identifiants sont ceux de l'appli (`12-79`, `P3-49`…).
  Une carte non reconnue est signalée dans `unresolved.jsonl`, jamais inventée.
- **Identifiants originaux conservés.** Si la source précise l'impression, elle est gardée
  (`id_origin: "source"`). Sinon l'impression canonique est choisie (`id_origin: "resolved"`).
  Les analyses regroupent les réimpressions avec `ckey()` (même calcul que l'appli).
  Exception documentée : la base contient deux cartes écrites de deux façons
  (« Hadès / Hades – Roi de l'Olympe », « Mickey Mouse – Détective / Detective ») ;
  le moteur réunit ces variantes d'écriture sous une seule clé au lieu de les compter à part.
- **Sources contrôlées.** Seule une source au statut `allowed` peut être importée.
  Les sources externes sont à `unverified` tant que leurs conditions n'ont pas été lues.
- **Aucune donnée personnelle inutile.** Les noms de joueurs ne sont jamais écrits :
  seul un pseudonyme HMAC est stocké.
- **Provenance partout.** Chaque tournoi, participation et match garde la liste de ses sources
  (`source_id`, `source_ref`, `collected_at`, `import_run`).

## Tables (`meta/db/*.jsonl`, une ligne par enregistrement, triées par `id`)

| Table | Contenu principal |
|---|---|
| `sources` | `id`, `name`, `url`, `kind` (manual/api/recap/community_site), `tos_status` (allowed/unverified/forbidden), `tos_url`, `tos_checked_at`, `tos_notes`, `attribution` |
| `tournaments` | `id`, `name`, `name_norm`, `date`, `format` (core/infinity/other), `period_id`, `country`, `organizer`, `players`, `structure` {rounds, best_of, top_cut}, `external_ids` {source: id}, `status` (active/pending_review/merged), `merged_into`, `sources[]` |
| `entries` | `id`, `tournament_id`, `player_id` (pseudonyme ou null), `rank`, `record` {w,l,d}, `decklist_id`, `deck_complete`, `archetype_id` (étape 3), `status` (active/merged), `merged_into`, `history[]`, `sources[]` |
| `decklists` | `id` (= empreinte du contenu), `fingerprint`, `functional_fingerprint` (par ckey), `cards[]` {card_id, qty, id_origin}, `total`, `inks`, `first_import_run` |
| `matches` | `id`, `tournament_id`, `round`, `phase` (swiss/top), `entry_a`, `entry_b`, `outcome`, `winner`, `games` {a,b,draws}, `status` (active/merged), `merged_into`, `history[]`, `sources[]` |
| `unresolved` | `id`, `line`, `qty`, `reason`, `tournament_id`, `entry_id`, `source_id`, `import_run`, `status` |
| `reviews` | rapprochements incertains ou ambigus : `tournament_id`, `level` (uncertain/ambiguous), `candidates[]` {id, level, score, reasons}, `status`, `decision`, `target`, `decided_by`, `decided_at`, `note`, `conflicts` |
| `merges` | journal des fusions : `target`, `merged`, `level`, `score`, `reasons`, `to_confirm`, `conflicts[]`, `at`, `by` |
| `import_runs` | journal des imports : `input_sha256` (empreinte du contenu, pas de nom de fichier), source, date, compteurs, conflits, avertissements |

## Format d'import (`lme-import/1`)

```json
{
  "schema": "lme-import/1",
  "source_id": "ctk-manual",
  "source_ref": "https://… (obligatoire sauf saisie manuelle)",
  "source_event_id": "identifiant du tournoi chez la source (facultatif)",
  "collected_at": "2026-12-08",
  "tournament": {"name": "…", "date": "2026-12-06", "format": "core", "country": "FR",
                 "organizer": "…", "players": 64, "structure": {"rounds": 6, "best_of": 3, "top_cut": 8}},
  "entries": [{"player": "Pseudo", "rank": 1, "record": "5-1-0",
               "deck": "4 Nom - Version\n4x Nom\nNom x4\n2 Nom - Version (12-79)"}],
  "matches": [{"round": 1, "a": "Pseudo", "b": "Autre", "result": "win", "reason": "played", "games": [2, 1]}]
}
```

`deck` accepte aussi une liste `[{"name": "…", "card_id": "12-79", "qty": 4}]`.

Contrôles stricts (l'import entier est refusé, sans aucune trace, si l'un échoue) :
- **quantités** : entier strictement positif (`0`, négatif, texte, décimal, booléen refusés),
  dans les listes structurées comme dans le texte (`0 Nom`, `-1 Nom`, `Nom x0`) ;
  une puce de liste (`- 4 Nom`, `* 2x Nom`) n'est pas un signe moins ;
- **numéro de ronde** : obligatoire, entier strictement positif ;
- **phase** : `swiss` ou `top` ; un joueur ne peut pas s'affronter lui-même.
Les noms français et anglais sont reconnus ; les noms anglais passent par les identifiants
Cardmarket / TCGplayer (fichier LorcanaJSON anglais, option `--en`).

## Dédoublonnage des tournois

| Niveau | Conditions | Action |
|---|---|---|
| **certain** | même identifiant d'événement chez la même source, ou nom + date + format + nombre de joueurs identiques sans organisateur contradictoire | fusion automatique |
| **probable** | dates à 1 jour près, même format, noms très proches (≥ 0,80), joueurs compatibles (écart ≤ max(2, 5 %)) | fusion automatique, notée `to_confirm` dans `merges` |
| **incertain** | dates à 3 jours près et noms proches (≥ 0,55), ou même organisateur le même jour | **pas de fusion** : tournoi `pending_review` + demande dans `reviews`, à trancher à la main |
| **ambigu** | plusieurs candidats impossibles à départager : deux « certains », deux « probables » ou plus, un « probable » et un « incertain » à moins de 0,05 de score, ou un « certain » sans identifiant d'événement commun concurrencé par un « probable » proche | **pas de fusion** : demande de validation avec la liste des candidats ; le tournoi cible doit être choisi explicitement |

Aucun candidat n'est jamais choisi arbitrairement. Un « certain » obtenu par identifiant
d'événement identique l'emporte sur les autres candidats.

Un indice contradictoire fort (format différent, plus de 3 jours d'écart, nombre de joueurs
très différent) exclut toute correspondance.

### Fusion (automatique ou validée à la main)

- Les participations d'un même joueur (même pseudonyme) sont réunies ; les champs vides sont
  complétés et les écarts journalisés comme conflits (valeur existante conservée).
- Les matchs sont remappés vers les participations cibles puis remis dans l'ordre canonique.
  Un match devenu identique à un match existant (même phase, même ronde, mêmes participations)
  est réuni avec lui : sources cumulées, résultat inconnu complété, contradiction journalisée.
- Rien n'est effacé : tournoi, participations et matchs absorbés restent dans `meta/db` avec
  `status: "merged"` et `merged_into`, et chaque enregistrement déplacé reçoit une ligne `history`.
  Les analyses ne liront que les enregistrements `status: "active"`.
- Le journal `merges` garde le niveau, le score, les raisons, l'auteur et tous les conflits.

Les decklists sont adressées par leur contenu : une liste identique n'est stockée qu'une fois.
Un fichier déjà importé est reconnu (empreinte du contenu) et ignoré.

## Transactions et sauvegarde

- `run_import()` et `decide()` s'exécutent dans `store.transaction()` : instantané complet des
  tables, restauré à l'identique si une erreur survient, quelle que soit l'étape atteinte.
  Rien n'est écrit sur disque avant `store.save()`.
- `save()` : chaque fichier est remplacé de façon atomique, mais plusieurs fichiers ne peuvent pas
  l'être ensemble. D'où un journal `_commit.json` : tous les fichiers temporaires sont écrits,
  puis le journal (point de validation), puis les remplacements. Après une interruption, le
  prochain `Store()` termine les remplacements si le journal existe, sinon garde l'ancien état et
  supprime les temporaires. Un seul processus doit écrire dans `meta/db` à la fois.

## Résultats de matchs

| Résultat | `outcome` | `winner` |
|---|---|---|
| victoire / défaite | `played` | `a` ou `b` |
| égalité | `played` | `draw` |
| abandon | `concession` | celui qui n'a pas abandonné |
| forfait | `forfeit` | celui qui n'a pas déclaré forfait |
| exemption (bye) | `bye` | `a`, sans adversaire |
| inconnu | `unknown` | `null` |

En entrée : `result` (win/loss/draw/unknown/bye, du point de vue de A), `reason`
(played/abandon/forfeit, appliqué au perdant) et `phase` (`swiss` par défaut, ou `top`).
Identité d'un match : tournoi + phase + ronde + paire de participations ; un match de Top Cut
n'est jamais confondu avec un match suisse de même numéro de ronde. Les deux joueurs sont rangés dans un ordre
canonique ; un même match vu par les deux joueurs n'est stocké qu'une fois. Quand deux enregistrements décrivent le même match :

| Situation | Traitement |
|---|---|
| même résultat, mêmes manches (ou manches absentes d'un côté) | réunis ; un score absent est complété par le score connu |
| même résultat, manches différentes | conflit `match.games` journalisé (`kept` / `incoming`) ; le score existant est conservé |
| résultat existant inconnu | complété par le résultat entrant |
| résultats généraux contradictoires | conflit `match.result` journalisé avec issue, vainqueur et manches des deux côtés ; l'existant est conservé |

Les sources des deux enregistrements sont toujours cumulées.

## Pseudonymisation

`player_id = "p_" + HMAC-SHA256(META_PSEUDO_KEY, nom normalisé)[:16]`.

Le nom du fichier importé n'est jamais enregistré (il peut contenir un nom de joueur ou de
boutique) : `import_runs` garde l'identifiant de l'import et `input_sha256`, l'empreinte du
contenu. Les tests vérifient qu'aucun nom de joueur n'apparaît dans les enregistrements,
les journaux (`import_runs`, `merges`, `reviews`, conflits) ni dans les messages d'erreur.
La clé est un secret (variable d'environnement, secret GitHub en CI). Elle doit rester
identique dans le temps. Sans clé, l'import est refusé ; `--anonymous` importe sans joueurs
(et donc sans matchs). Aucun pays, club ou autre donnée sur le joueur n'est stocké.

## Ligne de commande

```bash
export META_PSEUDO_KEY='…'                     # secret, 16 caractères minimum
python3 -m meta.engine.cli import tournoi.json --cards www/data/cards.json [--en en.json] [--dry-run]
python3 -m meta.engine.cli reviews             # rapprochements en attente
python3 -m meta.engine.cli decide v_xxx merge --by ctk [--target t_xxx] --note "même tournoi, nom différent"
python3 -m meta.engine.cli check --cards www/data/cards.json   # intégrité de meta/db
```

## Tests

```bash
python3 -m unittest discover -s meta/engine/tests -t .
META_CARDS=chemin/vers/cards.json python3 -m unittest discover -s meta/engine/tests -t .  # + base réelle
```

Couverture : identifiants et ckey, noms FR/EN, promos aux numéros qui se chevauchent,
cartes inconnues ou ambiguës, formats de lignes, non-modification de la base, contrôle des
sources, pseudonymisation (aucun nom dans `meta/db`), import complet, réimport, échec sans
écriture, conflits, trois niveaux de rapprochement, validation manuelle (fusion / distinct),
tous les résultats de matchs, doublons de matchs, reproductibilité octet pour octet de `meta/db`,
ambiguïtés de rapprochement, fusion manuelle (remappage, doublons, contradictions, historique),
annulation complète d'un import ou d'une fusion qui échoue, reprise après interruption de
`save()`, phases Swiss / Top Cut.

La CI (`.github/workflows/meta-engine.yml`) télécharge la vraie base de cartes et **échoue** si
elle est indisponible ; avec `META_REQUIRE_REAL=1`, le test sur la vraie base ne peut pas être
ignoré, et un seul test ignoré fait échouer le job. Le contrôle d'intégrité de `meta/db` est
toujours exécuté.
