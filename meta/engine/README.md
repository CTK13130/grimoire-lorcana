# Lorcana Meta Engine

Moteur indépendant qui construit la base de connaissances compétitives du Coach Lorcana.
Il ne modifie ni la base de cartes, ni l'interface de l'appli.

```
meta/
  db/                 données brutes (source de vérité, historisées par Git)
  engine/             moteur (Python 3.10+, bibliothèque standard uniquement)
    stats/            socle statistique commun (étape 1 du cahier)
    tests/            tests automatisés + extraits de la base de cartes
meta-stats.json       statistiques générées, entièrement reconstructibles (à partir de l'étape 1)
```

## Avancement

Numérotation du cahier des charges (révision 84, section « Ordre de développement »).

| Étape | Contenu | État |
|---|---|---|
| Base | Stockage, sources, cartes, pseudonymisation, import, doublons, matchs ; lots de corrections 1 (C1 à C4) et 2 (C5, C6, C7, S5) ; annulation des fusions et rejet des imports | fait (commits locaux de `meta-engine/lot-2`) |
| 0 | Prérequis de données : jeux de données, périodes, BO1 / BO3, types de nuls, rondes, format `lme-import/2` | fait (commits locaux de `meta-engine/lot-2`) |
| 1 | Socle : population et exclusions, dimensions, format d'indicateur, deux fichiers de sortie, listes blanches, fiabilité et refus, écriture reproductible | **en cours** (branche `meta-engine/etape-1`) : palier A (versions, clés, périmètres) validé ; palier B (format, fiabilité, registre, listes blanches) validé, ligne 20 bloquée en attente d’interprétation ; palier C (sorties, commandes, rapport, contrat de lecture) à valider |
| 2 | Simulateur et protocole de simulation | à faire |
| 3 | Variance et intervalles | à faire |
| 4 à 9 | Deck Analytics, Archetype Intelligence, Meta Overview, Performance Engine, Matchup Engine, Meta Evolution | à faire |
| 10 | Interface Coach | à faire |

Les connecteurs vers les sources externes attendent la vérification de leurs conditions
(prérequis S1, S2) ; aucune donnée réelle n'est importée.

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
| `tournaments` | `id`, `name`, `name_norm`, `date`, `format` (core/infinity/other), `period_id`, `country`, `organizer`, `players`, `structure` {rounds, best_of, top_cut}, `external_ids` {source: id}, `status` (active/pending_review/merged/rejected), `merged_into`, `rejection` {by, at, reason, review, import_runs, cancelled_reviews, cancelled_disputes} (tournoi rejeté seulement), `history[]`, `sources[]` |
| `entries` | `id`, `tournament_id`, `player_id` (pseudonyme ou null), `rank`, `record` {w,l,d}, `decklist_id`, `deck_validation` {received, complete, conform, total, inks, issues[]}, `deck_complete` (= deck_validation.complete), `archetype_id` (étape 3), `status` (active/merged), `merged_into`, `possible_duplicate_review`, `disputes[]` (contestations ouvertes), `history[]`, `sources[]` |
| `decklists` | `id` (= empreinte du contenu), `fingerprint`, `functional_fingerprint` (par ckey), `cards[]` {card_id, qty, id_origin, ckey}, `total`, `inks`, `issues[]`, `first_import_run` |
| `disputes` | données contestées : `field`, `records[]` {table, id}, `kept`, `incoming`, `detail`, `origin` {import_run / merge}, `status` (open/resolved/cancelled), `resolution` {decision, applied, previous, by, at, note}, `history[]` |
| `matches` | `id`, `tournament_id`, `round`, `phase` (swiss/top), `entry_a`, `entry_b`, `outcome`, `winner`, `games` {a,b,draws}, `status` (active/merged), `merged_into`, `history[]`, `sources[]` |
| `unresolved` | `id`, `line`, `qty`, `reason`, `tournament_id`, `entry_id`, `source_id`, `import_run`, `status` |
| `reviews` | demandes de validation. `kind: "tournament"` : `tournament_id`, `level` (uncertain/ambiguous), `candidates[]` {id, level, score, reasons}. `kind: "entry"` : `entry_id`, `candidates[]` {id, reasons}, `merge_id`. Communs : `status` (pending/decided/cancelled), `decision`, `target`, `decided_by`, `decided_at`, `note`, `conflicts`, `history[]` |
| `merges` | journal des fusions : `kind` (tournament/entry), `status` (applied/undone), `target`, `merged`, `level`, `score`, `reasons`, `to_confirm`, `conflicts[]`, `stats`, `log[]` {table, id, before, after_hash}, `target_before` / `target_after`, `created_reviews[]`, `created_links[]`, `at`, `by`, `undone_at`, `undone_by`, `undo_reason` |
| `identity_links` | équivalences de pseudonymes validées à la main : `a`, `b`, `status` (active/revoked), `created_by`, `created_at`, `note`, `revoked_*`, `history[]` |
| `import_runs` | journal des imports : `input_sha256` (empreinte du contenu, pas de nom de fichier), `card_base` {built, cards, file_sha256, identity_sha256, en_file_sha256}, `pseudo_scheme`, source, date, `imported_as` (tournoi créé), `tournament_id` (tournoi final), `merge_id`, compteurs (dont `decks_received`, `decks_conform`), conflits (avec `dispute_id`), avertissements |

## Jeux de données (étape 0)

Un dossier de données = un jeu de données, déclaré par le fichier `_dataset.json`
(`{"dataset": "real"}` dans `meta/db`). Chaque tournoi, participation, match et journal d'import
porte aussi le champ `dataset`.

| Jeu | Où il vit | Protection |
|---|---|---|
| `real` | `meta/db` uniquement | marqueur `real` ; tout autre jeu refusé à l'import ; un dossier marqué `real` ailleurs (chemins résolus, liens symboliques suivis), ou un `meta/db` qui serait lui-même un lien symbolique, est refusé à l'import comme à la lecture ; `check` échoue aussi si `meta/db` porte un autre marqueur ou contient un enregistrement d'un autre jeu |
| `test` | dossiers temporaires (`cli init-db DOSSIER --dataset test`) | marqueur `test` ; jamais dans `meta/db` |
| `simulation` | en mémoire ou dossiers temporaires (étape 2) | même règle que `test` |
| `reference` | jamais stocké : les 13 listes de `meta/decks.txt` seront lues au calcul (étape 4) | tout import `reference` est refusé ; un enregistrement `reference` est une erreur d'intégrité |

Un dossier sans marqueur reste lisible mais refuse tout import. `population(store, dataset=…)`
exige le jeu du dossier : demander `real` sur un dossier `test` échoue au lieu de rendre des données.
Un enregistrement sans `dataset` (antérieur au format 2) est une erreur d'intégrité : il se réimporte,
aucune migration automatique.

## Périodes de méta (étape 0)

Table `meta/db/periods.jsonl`, modifiée à la main comme `sources.jsonl`, **uniquement à partir de
pages officielles vérifiées** ; livrée vide. Deux sortes de lignes :

- **période** : `id`, `format` (core / infinity), `start`, `kind` (chapter_release / ban /
  rotation / other), `label`, `source_url` (https), `source_checked_at`, `checked_by` ; `note`
  facultatif ;
- **limite de vérification**, au plus une par format : `id`, `format`, `kind: "coverage"`,
  `verified_until` (dernière date jusqu'à laquelle les sorties et interdictions officielles ont été
  vérifiées), `source_url`, `source_checked_at` (pas antérieure à `verified_until`), `checked_by`.

`checked_by` : nom d'au moins deux caractères, sans espaces en début ou en fin ; `source_checked_at`
et `verified_until` ne peuvent pas être dans le futur. L'historique Git de la table donne en plus
l'auteur et la date de chaque modification.

La période d'un tournoi est **calculée à la lecture** : la période de son format dont le début est
le plus récent sans dépasser la date du tournoi (le jour de sortie appartient à la nouvelle période,
C9). Un tournoi postérieur à `verified_until` est exclu (`period_unverified`) ; sans limite pour son
format, un tournoi tombant dans la dernière période connue est exclu de même : il n'est **jamais**
rangé d'office dans la dernière période. Corriger la table ou la limite ne réécrit aucun
enregistrement ; `period_id` n'est plus écrit à l'import. Autres exclusions : date antérieure à la
première période ou table vide (`no_period`), format `other` (`format_other`). Une table invalide
n'est jamais utilisée à moitié.
`cli periods` liste les périodes et les tournois par période.

## Format d'import (`lme-import/2`)

```json
{
  "schema": "lme-import/2",
  "dataset": "real",
  "draws_distinguished": true,
  "source_id": "ctk-manual",
  "source_ref": "https://… (obligatoire sauf saisie manuelle)",
  "source_event_id": "identifiant du tournoi chez la source (facultatif)",
  "collected_at": "2026-12-08",
  "tournament": {"name": "…", "date": "2026-12-06", "format": "core", "country": "FR",
                 "organizer": "…", "players": 64, "structure": {"rounds": 6, "best_of": 3, "top_cut": 8}},
  "entries": [{"player": "Pseudo", "rank": 1, "record": "5-1-0",
               "deck": "4 Nom - Version\n4x Nom\nNom x4\n2 Nom - Version (12-79)"}],
  "matches": [{"round": 1, "a": "Pseudo", "b": "Autre", "result": "win", "reason": "played", "games": [2, 1]},
              {"round": 2, "a": "Pseudo", "b": "Autre", "result": "draw", "reason": "intentional"}]
}
```

Obligatoires en plus du format 1 : `dataset` (real / test / simulation, celui du dossier),
`draws_distinguished` (la source distingue-t-elle nul joué et nul volontaire ?) et
`tournament.structure.best_of` (1 ou 3 ; `best_of_top` facultatif pour le Top Cut, par défaut égal).
`structure` n'admet que `rounds` (entier > 0), `best_of`, `best_of_top` et `top_cut` (entier ≥ 0 ;
0 = pas de Top Cut, absent = inconnu) ; toute autre clé est refusée.
Les manches sont contrôlées selon le format : BO1, une manche au plus ; BO3, deux manches gagnées
au plus par joueur, jamais 2-2. Deux tournois de `best_of` différents ne sont jamais fusionnés
(demande de validation obligatoire, voir « Dédoublonnage »).

**Format 1 (`lme-import/1`)** : refusé à l'import. Conversion explicite, sans rien deviner :
`cli upgrade-import ANCIEN.json --out NOUVEAU.json --dataset … --best-of 1|3 [--best-of-top 1|3]
--draws distinguished|undistinguished`. L'original n'est jamais modifié ; la sortie ne peut être ni
dans `meta/db` ni un fichier existant ; un `best_of` contraire au fichier est refusé ; un fichier qui
contient des nuls n'est convertible qu'en `undistinguished` (le format 1 ne sait pas dire si un nul
était volontaire) ; un `dataset` ou un `draws_distinguished` déjà présent et différent de l'option
est refusé (jamais remplacé) ; un motif inconnu du format 1 (`penalty`, `intentional`) est refusé.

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
| **certain** | même identifiant d'événement chez la même source ; ou, avec un **organisateur commun clairement identifié** et sans pays différent : même nom informatif, même date, même format, même nombre de joueurs connu | fusion automatique |
| **probable** | organisateur commun identifié, pas de pays différent, noms informatifs très proches (≥ 0,80) sans contradiction, dates à 1 jour près, même format, joueurs compatibles (écart ≤ max(2, 5 %)) | fusion automatique, notée `to_confirm` dans `merges` |
| **incertain** | dates à 3 jours près et noms informatifs proches (≥ 0,55), ou même organisateur le même jour. C'est aussi le niveau **maximal** sans organisateur commun, avec des pays différents, des noms contradictoires, ou quand le candidat est lui-même en attente de validation | **pas de fusion** : tournoi `pending_review` + demande dans `reviews`, à trancher à la main |
| **ambigu** | plusieurs candidats impossibles à départager : deux « certains », deux « probables » ou plus, un « probable » et un « incertain » à moins de 0,05 de score, ou un « certain » sans identifiant d'événement commun concurrencé par un « probable » proche | **pas de fusion** : demande de validation avec la liste des candidats ; le tournoi cible doit être choisi explicitement |

Aucun candidat n'est jamais choisi arbitrairement. Un « certain » obtenu par identifiant
d'événement identique l'emporte sur les autres candidats.

Un indice contradictoire fort (format différent, plus de 3 jours d'écart, nombre de joueurs
très différent) exclut toute correspondance.

**BO1 / BO3 différents (P5).** Jamais de fusion automatique ni de séparation silencieuse : si les
autres indices rapprochent les deux tournois (ou si l'identifiant d'événement est le même), le
niveau est ramené à « incertain » et une demande de validation est créée (tournoi exclu tant
qu'elle est en attente). « distinct » enregistre deux événements ; « merge » est refusé tant que
l'incohérence n'est pas corrigée (fichier erroné à corriger puis réimporter). Même règle pour
deux formats différents portant le même identifiant d'événement.

**Noms (correction C1).** Les mots génériques (tournoi, weekly, cup, boutique, store, ligue…),
les mots vides, les nombres et les lettres isolées ne sont pas des preuves. Un nom sans mot
informatif (« Tournoi Lorcana », « Weekly », « Boutique A ») ne rapproche jamais deux
événements. L'inclusion d'un nom dans l'autre ne compte que si le plus court a au moins deux
mots informatifs. Deux noms qui ont chacun un élément absent de l'autre (« Boutique A » /
« Boutique B ») se contredisent. Chaque candidat garde ses raisons : similarité, organisateur
(common / different / missing), pays (same / different / unknown), écart de dates, joueurs,
et le motif d'exclusion de la fusion automatique.

### Fusion (automatique ou validée à la main)

Un import est toujours enregistré dans son propre tournoi. S'il correspond de façon certaine
ou probable à un tournoi existant, il y est fusionné par `merge.merge_tournaments()`, la même
fonction que pour une fusion validée à la main : toutes les fusions sont journalisées de la
même façon et toutes sont annulables.

- Les participations sont réunies **uniquement si l'identité du joueur est établie** : même
  pseudonyme, ou pseudonymes déclarés équivalents dans `identity_links`. Les champs vides sont
  complétés et les écarts journalisés comme conflits (valeur existante conservée).
- **Participations sans identité établie (correction C3).** Le rang et la decklist ne suffisent
  jamais (deux joueurs ex aequo peuvent avoir la même liste). Une participation qui ressemble à
  une participation du tournoi cible (même rang, listes identiques ou absentes d'un côté) est
  gardée séparément, marquée `possible_duplicate_review`, et une demande `kind: "entry"` est
  créée. Décision : `same` (réunies, équivalence d'identité créée si les deux ont un pseudonyme,
  annulable) ou `distinct`. Les participations d'un même fichier ne sont jamais réunies par
  rang et liste.
- Les matchs sont remappés vers les participations cibles puis remis dans l'ordre canonique.
  Un match devenu identique à un match existant (même phase, même ronde, mêmes participations)
  est réuni avec lui : sources cumulées, résultat inconnu complété, contradiction journalisée.
- Rien n'est effacé : tournoi, participations et matchs absorbés restent dans `meta/db` avec
  `status: "merged"` et `merged_into`, et chaque enregistrement déplacé reçoit une ligne `history`.
  Les analyses ne liront que les enregistrements `status: "active"`.
- **Tournoi (P5).** Date, nombre de joueurs, pays, organisateur et chaque clé de `structure`
  (`rounds`, `top_cut`, `best_of_top`) sont comparés : une valeur absente est complétée
  (journalisée, annulable), une valeur différente ouvre une contestation (`tournament.date`,
  `tournament.structure.rounds`…), la valeur existante restant en place. Les noms différents ne
  sont pas contestés : ils sont listés dans `name_variants` du journal, et la variante reste sur
  le tournoi absorbé. Deux formats ou deux `best_of` différents ne sont jamais fusionnés.
- Le journal `merges` garde le niveau, le score, les raisons, l'auteur, tous les conflits, et
  le journal de restauration : état exact « avant » de chaque enregistrement touché, empreinte
  de son état « après » (hors historique), champs du tournoi cible avant / après (dont date et
  structure).

### Annulation d'une fusion (correction C2)

`merge.unmerge(store, merge_id, by=, reason=, integrity=check)` ou
`python3 -m meta.engine.cli unmerge g_xxx --by ctk --reason "…"`.

- Les enregistrements touchés retrouvent leur état exact d'avant la fusion ; leur historique
  est conservé et reçoit un événement `unmerge`. Le tournoi absorbé retrouve **son statut
  exact d'avant la fusion** : « en attente » (`pending_review`) après une fusion décidée à la
  main depuis une demande, « actif » après une fusion automatique à l'import. Le comportement
  est le même pour les deux : chaque tournoi retrouve son état d'avant, statut et demandes compris.
- La demande de validation à l'origine de la fusion est **rouverte** (`pending`) : sa décision
  précédente (décision, cible, auteur, date, note, fusion, conflits) est copiée dans un événement
  `reopened` de son historique avant d'être effacée des champs courants. Une nouvelle décision
  est alors possible (`distinct`, `merge` vers un candidat, `reject`). Même mécanisme pour une
  demande de doublon de participation (`same` annulé).
  Les sources ajoutées par la fusion sont retirées du tournoi cible, les champs qu'elle avait
  remplis sont rétablis. Les demandes de doublon créées par la fusion et encore en attente
  sont annulées (`cancelled`) ; les équivalences d'identité qu'elle a créées sont révoquées.
- Les données ajoutées au tournoi cible **après** la fusion, sans lien avec elle, restent en place.
- L'annulation est **refusée**, avec la liste des raisons, si : un enregistrement touché a été
  modifié depuis (import ultérieur, décision, autre fusion) ; un match ou une demande créés
  depuis référencent une participation à déplacer ; le tournoi cible a lui-même été fusionné
  depuis (annuler d'abord cette fusion : les annulations se font dans l'ordre inverse) ; un
  champ du tournoi cible posé par la fusion a changé (date et structure comprises) ; la fusion
  n'a pas de journal ; la demande d'origine a disparu, n'est plus décidée ou ne vise plus cette
  fusion ; un des deux tournois a été rejeté. Les contestations du tournoi cible créées par la fusion sont annulées et
  retirées de sa liste.
- L'intégrité complète est vérifiée avant et après ; toute anomalie annule l'opération.
- Rien n'est supprimé : la fusion reste dans `merges` avec `status: "undone"`, l'auteur,
  la date et le motif.

Un tournoi en attente de validation n'est fusionné que par la décision de sa propre demande
(`decide … merge`) : une fusion directe par l'API est refusée.

### Rejet d'un import erroné

Un import erroné (mauvais fichier, BO erroné, événement inexistant…) est **rejeté**, jamais
supprimé : `status: "rejected"`, statut **définitif** (aucune commande ne le réactive).

- Depuis une demande de tournoi en attente : `decide(store, v_xxx, "reject", by=, note=motif)`
  ou `cli decide v_xxx reject --by ctk --note "BO1 erroné, fichier corrigé importé"`.
- Sur un tournoi actif et isolé : `review.reject_tournament(store, t_xxx, by=, reason=)` ou
  `cli reject t_xxx --by ctk --reason "événement inexistant"`.
- **Motif obligatoire** (texte non vide). Auteur, date, motif, demande et imports concernés sont
  enregistrés dans `rejection` ; un événement `rejected` est ajouté aux historiques.
- **Données conservées** : participations, matchs, listes, cartes non reconnues, journaux
  d'import et historiques restent en base.
- **Refusé, sans aucune modification**, si le tournoi est fusionné ou déjà rejeté (ou en attente,
  pour le rejet direct : décider sa demande avec `reject`), s'il est la cible d'une fusion de
  tournois appliquée ou contient une fusion de participations appliquée (annuler d'abord), ou
  s'il est candidat d'une autre demande en attente (la décider d'abord).
- Ses demandes de doublon en attente et ses contestations ouvertes passent à `cancelled`, avec
  le motif et l'auteur dans leur historique (rien n'est supprimé ni écrasé) ; leurs identifiants
  sont listés dans `rejection`.
- **Jamais compté** : toutes ses participations et tous ses matchs sont exclus de la population
  (`tournament_rejected`), quelle que soit la politique.
- **Jamais réactivé** : refusé comme source ou cible d'une fusion (tournois ou participations) ;
  jamais candidat d'un rapprochement — un import qui lui ressemble est enregistré normalement,
  avec l'avertissement « ressemble au tournoi rejeté … » dans le rapport et le journal d'import ;
  le même fichier réimporté est reconnu (`already_imported`) ; aucune contestation ne peut être
  résolue sur ses données ; sa demande, décidée `reject`, est close.
- Contrôle d'intégrité : bloc `rejection` complet, ni demande en attente, ni contestation ouverte,
  aucun candidat rejeté dans une demande en attente, aucune fusion appliquée qui le touche, et
  pas de bloc `rejection` sur un tournoi non rejeté.

Contrôle d'intégrité des demandes : un tournoi en attente a exactement une demande de tournoi en
attente, une demande en attente vise un tournoi en attente, une demande décidée `merge`
correspond à une fusion appliquée et une demande décidée `reject` à un tournoi rejeté.

Les decklists sont adressées par leur contenu : une liste identique n'est stockée qu'une fois.
Un fichier déjà importé est reconnu (empreinte du contenu) et ignoré.

## Données contestées (correction C5)

Un conflit entre deux sources n'est plus seulement journalisé : il devient une **contestation**
(`disputes`), et chaque donnée visée (participation, match, tournoi) porte son identifiant dans
`disputes[]` tant qu'elle est ouverte. L'origine est tracée (`import_run` ou `merge`). La valeur
existante reste en place, la valeur entrante est conservée dans la contestation.

- Résolution : `disputes.resolve(store, id, "keep" | "incoming" | "value", by=, note=, value=)`
  ou `cli resolve`. La valeur appliquée, la valeur précédente, l'auteur, la date et la note sont
  enregistrés ; la contestation passe à `resolved` et reste en base ; la donnée reçoit un
  événement `dispute_resolved` dans son historique.
- Valeur saisie à la main (`value`) : **note obligatoire** (justification, source consultée) et
  valeur validée selon le champ avec les règles de l'import (résultat et manches selon le BO,
  rang, bilan, joueurs, date, rondes, Top Cut, BO du Top Cut, pays, organisateur, identifiant).
  `keep` et `incoming` reprennent une valeur déjà fournie par une source : note facultative.
  Un nul précisé par une valeur saisie est tracé sur le match (`manual_result`) et admis par
  le contrôle d'intégrité même si aucune source ne distingue les nuls.
- Une résolution qui introduirait une erreur d'intégrité (par exemple garder 5 rondes alors
  qu'un match a lieu en ronde 6) est refusée et entièrement annulée.
- Population : une contestation ouverte sur la date, le nombre de joueurs ou la structure d'un
  tournoi l'exclut entièrement (`tournament_contested`) ; sur le pays, l'organisateur ou un
  identifiant externe, le tournoi est seulement signalé (`tournament_flagged`).
- Aucune contestation n'est supprimée. L'annulation de la fusion qui l'a créée la passe à
  `cancelled` ; une fusion dont une contestation a été tranchée depuis ne peut plus être annulée
  sans perdre cette décision (refus motivé).
- Changer la decklist d'une participation (`incoming` sur `entry.decklist_id`) n'est possible que
  si la participation d'origine de cette liste existe (fusion) : sinon refus, jamais de liste
  reconstituée.

## Validation des decklists (correction C6)

| Notion | Définition |
|---|---|
| **reçue** | une liste a été fournie, même si aucune carte n'a été reconnue |
| **complète** | reçue, et toutes ses lignes sont reconnues : son contenu est entièrement connu |
| **conforme** | complète, au moins 60 cartes, au plus 4 exemplaires par carte (réimpressions regroupées par ckey), au plus 2 encres (une carte bicolore compte ses deux encres) |

Les limites d'exemplaires différentes de 4 sont **lues dans le texte des cartes**, jamais
supposées : dans la base actuelle, Chiot dalmatien – Frétille de joie (99), Microrobots (sans
limite), La Pantoufle de verre (2). Une liste non conforme est conservée avec ses problèmes
(`issues` : `under_60`, `too_many_copies`, `too_many_inks`, `unknown_cards`,
`no_identified_card`). La légalité dans un format (Core / Infinity) n'est pas contrôlée ici.

Changement de sens à connaître : `deck_complete` signifiait « aucune carte inconnue et au moins
60 cartes » ; il signifie maintenant « complète » au sens ci-dessus (une liste de 59 cartes
entièrement reconnue est complète mais non conforme). Pour les analyses, seul `conform` compte.

## Traçabilité de la base de cartes (correction C7)

- Chaque import enregistre `card_base` : date de génération, nombre de cartes, empreinte du fichier,
  empreinte d'identité (identifiant → clé de regroupement et encres : tout ce qui change le sens
  d'une liste ; un coût ou un prix ne la change pas), empreinte du fichier de noms anglais.
- Chaque carte reconnue garde son `ckey` au moment de l'import.
- `cards.divergences(store, index)` / `cli divergences` / `cli check --cards` : carte disparue
  (`missing`) ou dont le sens a changé (`remapped`) → erreur ; liste ancienne sans ckey
  (`no_snapshot`) → lisible, signalée, pas d'erreur.
- Un import qui retrouverait une liste déjà enregistrée dont une carte a changé de sens est refusé :
  aucun remappage silencieux.

## Population analysable (C5, C6, S5) — point de connexion du futur moteur statistique

`population.population(store, policy)` ne calcule aucune statistique : elle dit quelles données
peuvent être comptées et pourquoi les autres sont écartées (`summary()` : effectifs par motif).

- **Tournoi rejeté** : participations et matchs toujours exclus (`tournament_rejected`), aucune
  politique ne les réintègre.
- **Participation comptée** : active, tournoi actif (ni fusionné, ni en attente, ni rejeté), pas de doublon
  possible en attente de décision (S5), pas contestée (C5). Politique modifiable :
  `exclude_possible_duplicates` / `exclude_contested` à `False` → gardées mais signalées (`flags`).
- **Liste utilisable** : participation comptée et liste **conforme**. Une liste reçue mais non
  conforme, incomplète, ou antérieure à la validation n'est jamais utilisée comme deck valide.
- **Match compté** : actif, tournoi actif, résultat `played` (ni abandon, ni forfait, ni exemption,
  ni inconnu), non contesté, deux participations comptées.
- **Doublons possibles (S5)** : conservés en base, marqués, exclus par défaut tant que la demande
  est en attente ; « distinct » les réintègre, « même joueur » les réunit (comptés une fois).
  Annuler une décision « même joueur » rouvre la demande (le doute revient, l'historique garde
  la décision annulée).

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
| nul joué (`reason: played`) | `played` | `draw` |
| nul volontaire (`reason: intentional`) | `intentional_draw` | `draw` |
| nul d'une source qui ne distingue pas les nuls | `draw_unspecified` | `draw` |
| match perdu sur pénalité signalée (`reason: penalty`) | `penalty` | celui qui n'a pas été pénalisé |
| abandon | `concession` | celui qui n'a pas abandonné |
| forfait | `forfeit` | celui qui n'a pas déclaré forfait |
| exemption (bye) | `bye` | `a`, sans adversaire |
| inconnu | `unknown` | `null` |

En entrée : `result` (win/loss/draw/unknown/bye, du point de vue de A), `reason`
(played/abandon/forfeit/penalty, appliqué au perdant ; pour un nul : played ou intentional,
obligatoire si `draws_distinguished`, interdit sinon) et `phase` (`swiss` par défaut, ou `top`).
Population : nul joué compté et marqué `draw_played` ; nul volontaire, nul non précisé et pénalité
exclus avec leur motif. Deux sources sur le même match : un nul non précisé est complété par un nul
précisé ; nul joué contre nul volontaire devient une contestation (la valeur existante reste).

**Rondes (S10).** `check` refuse une participation présente deux fois dans la même ronde et la même
phase, et une ronde suisse au-delà de `structure.rounds` ; des rondes manquantes ne sont qu'un
avertissement.

**Aucune opération ne crée d'erreur d'intégrité (étape 0).** `run_import()`, `merge_tournaments()`
et `merge_entries()` (donc aussi `decide`) comparent le contrôle d'intégrité avant et après
l'opération : si une erreur nouvelle apparaît, l'opération est refusée et la transaction rétablit
l'état exact d'avant ; rien n'est enregistré sur disque.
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

**Normalisation (schéma `pseudo-v2`, correction C4).** Forme Unicode, casse, accents, espaces,
ponctuation et symboles sont neutralisés : « Alice Martin », « alice.martin »,
« ALICE_MARTIN », « Alice-Martin », « Alicé Martin » donnent le même pseudonyme. Ne sont pas
réunis automatiquement : inversion prénom/nom, initiales, surnoms, fautes de frappe, étiquettes
d'équipe. Ces cas passent par la **table d'équivalences** `identity_links`, validée à la main
(`link` / `unlink`, ou décision `same` sur une demande de doublon). Les participations gardent
leur pseudonyme d'origine ; l'identité commune est calculée à la lecture, donc révoquer une
équivalence ne réécrit rien. Les équivalences révoquées restent avec leur historique.
`import_runs.pseudo_scheme` indique le schéma utilisé.

Le nom du fichier importé n'est jamais enregistré (il peut contenir un nom de joueur ou de
boutique) : `import_runs` garde l'identifiant de l'import et `input_sha256`, l'empreinte du
contenu. Les tests vérifient qu'aucun nom de joueur n'apparaît dans les enregistrements,
les journaux (`import_runs`, `merges`, `reviews`, conflits) ni dans les messages d'erreur.
La clé est un secret (variable d'environnement, secret GitHub en CI). Elle doit rester
identique dans le temps. Sans clé, l'import est refusé ; `--anonymous` importe sans joueurs
(et donc sans matchs). Aucun pays, club ou autre donnée sur le joueur n'est stocké.

## Socle statistique (étape 1)

Paquet `meta/engine/stats/`. Il ne calcule aucune statistique de module : il prépare des données
contrôlées, identifiées et découpées, que les modules utiliseront.

**Clés d'identification** (`stats/keys.py`) — aucune clé ne contient de nom de joueur :

| Objet | Clé |
|---|---|
| Personne | pseudonyme résolu par les équivalences **actives** (deux pseudonymes liés = une personne ; une équivalence révoquée ne lie plus) ; participation sans pseudonyme = personne distincte `sans_pseudonyme:<id>`, marquée `anonymous` |
| Liste | `exact` = `decklist_id` ; `functional` = empreinte fonctionnelle (réimpressions regroupées par ckey) |
| Archétype | version des définitions + identifiant ; à l'étape 1, toujours `non_classe` / `aucune`. « Non classé » n'est jamais un archétype |
| Tournoi, match | identifiants internes |

**Périmètres** (`stats/scope.py`) — dimensions : jeu, format, période, phase (`swiss`, `top`,
ou `-` pour une participation), nombre de manches (BO du tournoi pour une participation, BO de la
phase pour un match), version des définitions. Identifiant lisible :
`test|core|test-core-p1|swiss|3|aucune`. `mixing()` rend les dimensions mélangées d'un ensemble
de périmètres (`melange_formats`, `melange_periodes`, `melange_phases`, `melange_manches`,
`melange_definitions`, `melange_jeux`) : tout mélange non pondéré est refusé ; aucun regroupement
pondéré n'est produit à l'étape 1. La source n'est pas une dimension : chaque périmètre liste ses
sources et signale une source unique (`single_source`).

**Contrôle avant calcul** (`prepare(store, dataset, index=, policy=)`) : refus complet
(`PrepareRefused`, rien n'est calculé) si le jeu demandé n'est pas celui du dossier, si le
contrôle d'intégrité signale une erreur, ou si la table des périodes est invalide. Ensuite,
seuls les enregistrements comptés par la population reçoivent leurs clés et leur périmètre ; la
période d'un match est celle de son tournoi (`periods.assignments`, la fonction de la
population). `prepare` ne modifie rien.

**Période inconnue** (refus obligatoire du cahier : « période de méta inconnue pour plus de 10 %
des données ») : par format, parmi les participations (et, séparément, les matchs) qui seraient
comptées si leur période était connue, part de celles dont la période est inconnue (`no_period`
ou `period_unverified`). Comparaison exacte en fractions : 10 % exactement est admis, au-delà
tous les périmètres du format portent le refus `periode_inconnue`.

**Contrôle des listes** (palier B, décision A9) : une troisième unité, calculée à part, jamais
mélangée aux participations et aux matchs. Seules les listes conformes comptent (cahier :
« listes : uniquement les listes conformes pour toute analyse de deck ») ; même seuil, même
comparaison exacte, même refus du format entier. Chaque périmètre porte un effectif `lists`.

**Exclusions par jeu, format et unité** (`prepare()["excluded"]`, décision A6) : participations
et matchs avec les motifs de la population, listes avec `no_deck`, `deck_incomplete`,
`deck_not_conform`. Une exclusion à plusieurs motifs est comptée sous chacun d'eux.

## Indicateurs, fiabilité et registre (étape 1, palier B)

Aucun indicateur de module n'est encore calculé : ces fichiers fixent ce qu'un résultat doit
respecter avant toute publication. Référence : cahier rev 84, exports figés dans
`stats/sources/cahier-rev84-grille.json` et `cahier-rev84-listes.json` (textes recopiés, jamais
modifiés). `python3 -m meta.engine.stats.build` reconstruit `grille-v1.json` et
`registre-v1.json` à partir de ces exports ; `--check` vérifie sans rien écrire que les fichiers
du dépôt sont identiques octet pour octet (test `test_construction.py`).

| Fichier | Rôle |
|---|---|
| `stats/indicator.py` | Format commun : champs du cahier (`id` … `inputs`) ; refus au même format, avec `value: null` et `refusal` (motif obligatoire) ; validation |
| `stats/sample.py` | Échantillon : effectifs par unité, G^eff = (Σ m_g)² / Σ m_g² en fractions exactes, G_T^eff, G_P^eff par rôle, part de la première personne, listes, part sans pseudonyme |
| `stats/grid.py`, `stats/grille-v1.json` | Les 22 lignes de la grille, textes recopiés mot pour mot, seuils et conditions codés |
| `stats/build.py`, `stats/sources/` | Construction reproductible de la grille et du registre depuis les exports figés |
| `stats/reliability.py` | Décision : conditions de refus, statut, niveau, critères déterminants, destination |
| `stats/registry.py`, `stats/registre-v1.json` | 41 identifiants des modules, listes blanches, liste « jamais » |
| `stats/whitelist.py` | Lectures autorisées du Coach et de Meta Evolution |

**Ordre de priorité** (décision P1) : refus obligatoires ; identifiant sans ligne de grille ;
conditions « Refus si » de la ligne, toutes évaluées ; méthode non disponible ; exploratoire ;
ligne à interprétation non validée ; anecdotique ; niveau F, M ou B puis plafonds. Une condition
explicite de la grille n'est jamais remplacée par un classement anecdotique.

**Conditions « Refus si »** : toutes évaluées avant tout classement. Huit sont évaluées par le
moteur à partir de l'indicateur : valeur 0 ou 1 et grappes effectives < 5 (lignes 1 et 11 par
renvoi), moins de 15 matchs hors A (2), moins de 5 personnes effectives d'un côté (5, deux côtés
exigés), attendu < 5 (8), moins de 5 listes conformes de A (13), moins de 10 listes (15), moins
de 4 périodes (19). Les autres sont évaluées par le module : vrai, faux ou non calculable. Une
condition vraie refuse (`condition_de_ligne`) ; sans réponse (`condition_non_evaluee`) ou non
calculable (`condition_non_calculable`), elle bloque aussi : jamais tenue pour fausse.

**Ligne 20** (`matchup.ev_observed`) : « Toutes les cases utilisées au moins F » et « Celle des
cases » ne sont pas encore interprétées ; après les conditions et la remarque exploratoire, la
ligne est refusée (`regle_non_validee`) : aucune publication automatique.

**Statuts** (A2, A3, P2) : publiable, exploratoire, refus — les trois du cahier. Un refus a une
valeur vide, un motif et pas de niveau. Un anecdotique est un publiable de niveau
« anecdotique » (sous le minimum ou la diversité de F, ou « moins de 5 nuls ») : valeur en
effectifs `{"effectif", "sur"}`, sans pourcentage ni intervalle, seulement dans
`meta-stats-expert.json`, jamais au Coach.

**Niveau** : le plus bas des critères (minimums ≥, diversité ≥), puis plafonds : statut de
couverture `non_demontree` (aucun protocole passé : « faible » au plus, largeur non évaluée),
source unique (« moyenne » au plus), plus de 10 % sans pseudonyme (« faible » ; part inconnue :
refus `condition_non_calculable`), une personne
au-delà de 25 % des observations sur les lignes qui ont un critère de diversité (A4 : lignes 1
à 5, 7 à 9, 11 à 17, 18 et 20), remarque « au plus F » remplie. Aucun indicateur ne dépasse
« faible » à l'étape 1.

**Méthode non disponible** (A8) : `perf.compare` et `evo.delta` exigent la sélection de
Benjamini–Yekutieli (étape 3) : refusés jusqu'à ce qu'elle soit disponible et validée.

**Sans ligne de grille** : 20 identifiants, dont `deck.core` et `evo.emergence`, inscrits sur
la liste blanche du Coach mais toujours refusés. Aucun seuil ni identifiant n'est créé.

**Listes blanches** : lecture seulement d'un identifiant de la liste du lecteur, publiable de
niveau faible à bonne. `perf.pilot_level` n'est pas un indicateur autorisé du Coach (il n'est
pas sur sa liste, `access` le refuse) : c'est le complément obligatoire de `perf.wr` (« toujours
avec perf.pilot_level »). `select()` rend `autorises`, `complements` (complément rattaché à son
`perf.wr`, même sujet et même périmètre) et `refus` ; un `perf.wr` sans complément lisible est
refusé (`complement_obligatoire_absent`). Inaccessibles
pour l'instant : `deck.core`, `evo.emergence`, `perf.compare`, `evo.delta`, `evo.slope`.

**Mot « garanti »** (A7, P3) : « garanti », « garantie », « garantis », « garanties », mots
entiers, interdits dans les textes destinés à l'utilisateur (nom, estimand, description de la
méthode, mentions, motif de refus, libellés des critères). Les champs techniques sont validés
par vocabulaire ou par format ; un identifiant de source qui contient un de ces mots est signalé,
sans blocage.

**Échantillon** (A5) : ajoute le nombre de listes et la part de participations sans pseudonyme
aux champs du cahier. Aucun nom, aucun pseudonyme, aucune clé de personne dans un indicateur.
Part sans pseudonyme, définition unique (cahier : « dans le périmètre ») : sur toutes les
participations comptées du périmètre de participations de l'indicateur (même jeu, format,
période, BO et définitions, phase ignorée), avec ou sans liste, tous archétypes et non classés ;
hors participations écartées par la population et autres périmètres.

**Emplacements** : `reliability` = `{level, criteria}` (« avec les critères qui ont fixé le
niveau ») ; chaque critère porte `determinant`. Sans intervalle à l'étape 1, le statut de
couverture `non_demontree` est porté par le critère « largeur » (`statut_couverture`) et la
mention « Couverture non démontrée » figure dans `method.mentions` (effet prévu par le cahier).
Quand un intervalle existera, son statut sera dans `interval`.

**Dépendance du palier C** : à l'écriture de `meta-stats.json`, refuser tout indicateur d'un
jeu non réel (`public_problems(ind, "real")`, déjà testé pour test, simulation et reference).
Remplie au palier C : barrière B4 ci-dessous.

## Sorties, commandes et contrat de lecture (étape 1, palier C)

Décisions validées le 10 décembre : D1 à D9 et barrières B1 à B5. Aucun indicateur de module
n'est calculé : la commande écrit des listes d'indicateurs vides ; les cloisons sont prouvées avec
des indicateurs fictifs passés par les tests.

| Fichier | Rôle |
|---|---|
| `stats/fingerprints.py` | Empreintes SHA-256 sur une représentation canonique : dossier de données (indépendante de l'ordre des lignes), cartes, politique, table des périodes |
| `stats/output.py` | Écriture des deux fichiers ensemble ou de rien ; barrières B2 à B5, destination recalculée, blocages rejoués |
| `stats/reader.py` | Relecture indépendante (B5) et contrat de lecture du Coach et de Meta Evolution |
| `stats/report.py` | Rapport HTML autonome construit à partir des deux fichiers seulement |
| `tests/demo.py` | Jeu de démonstration fictif (dossier temporaire) |

**Fichiers** (D1, D4, D7) : `meta-stats.json` et `meta-stats-expert.json` pour `real` seulement,
lu dans le vrai `meta/db` ; `meta-stats.test.json`, `meta-stats.simulation.json` (et leurs
fichiers experts) sinon ; `reference` refusé à l'étape 1. Le fichier publiable ne contient que ce
qu'il faut pour le lire : `fichier`, `format`, `jeu`, `moteur`, `empreintes` (base, cartes,
politique de population, table des périodes, grille, registre), `execution_sha256`,
`regles_de_lecture`, `indicateurs` (publiables de niveau faible à bonne). Le fichier expert porte
l'en-tête complet, la politique et les effectifs de la population, les périmètres et leurs
effectifs, les exclusions par motif (`exclusions`), le nombre d'enregistrements écartés
(`enregistrements_exclus`), les formats refusés, les anecdotiques, exploratoires et refus (une
seule liste ; un refus porte `status: "refus"`), et l'empreinte du fichier publiable de la même
exécution. Chaque indicateur est dans un seul fichier.

**Motifs d'exclusion** : un même enregistrement peut porter plusieurs motifs. Exemple du jeu de
démonstration : une seconde saisie du même tournoi est fusionnée automatiquement ; ses
participations sont « absorbées par une fusion » (`inactive`) et appartiennent à un tournoi non
actif (`tournament_not_active`) ; son match porte en plus `entry_excluded`. Un tel enregistrement
est écarté une fois (`enregistrements_exclus`, effectifs de population) et compte une fois par
motif (`exclusions`, champ `excluded` des indicateurs) : la somme des motifs peut dépasser le
nombre d'enregistrements écartés. Les effectifs comptés ne comptent jamais un enregistrement
écarté. Le rapport affiche les deux nombres séparément.

**Empreintes** (D2, D3) : SHA-256, résistant aux collisions (aucune collision connue ; ce n'est
pas une impossibilité absolue), calculé sur une forme canonique : pour chaque table, lignes
réécrites en JSON canonique et triées ; marqueur compris ; seul `README.md` exclu ; tout autre
fichier (journal d'écriture, temporaire, inconnu) fait refuser le calcul. Le champ `inputs` de
chaque indicateur porte les empreintes de la base, des cartes (identité), de la politique de
population et de la table des périodes, du moteur, de la grille et du registre (décision 5 du plan
d'étape, confirmée le 14 décembre) ; les mêmes sont dans l'en-tête publiable.

**Chemin de la base** : résolu une seule fois au début de l'exécution (liens symboliques suivis),
puis réutilisé pour l'empreinte, la lecture, B1 et B2. Un lien vers `meta/db` désigne le même
dossier et est accepté ; une copie de `meta/db`, un dossier temporaire ou un `meta/db` devenu
lui-même un lien sont refusés comme `real`. Un clone complet du dépôt a son propre `meta/db` :
la publication devra se faire depuis le dépôt officiel.

**Barrières contre les données non réelles** (chacune dans un code distinct, chacune prouvée
seule par un test qui neutralise réellement les quatre autres) :

| Barrière | Code | Rôle |
|---|---|---|
| B1 | `dataset.py`, `integrity.py`, `scope.prepare()` | `real` seulement dans le vrai `meta/db` ; chaque enregistrement du jeu du dossier |
| B2 | `output._b2_noms()` | Noms déduits du jeu, aucun paramètre de nom ; noms sans suffixe seulement pour le vrai `meta/db` |
| B3 | `output._b3_rattachement()` | Indicateur rattaché à un périmètre de cette exécution : périmètre, exclusions, effectif, grille, registre, moteur, empreintes |
| B4 | `output._b4_jeu()` → `reliability.public_problems()` | Jeu de l'indicateur = jeu du fichier publiable |
| B5 | `reader.verify_publication()` | Relecture de la paire, écrite sans importer `output.py` ni `reliability.py` ; échec : fichiers retirés |

Limites conservées : B1 et B2 dépendent du même chemin de référence de `meta/db` ; B5 vérifie la
cohérence d'un fichier, pas son authenticité (un fichier modifié à la main de façon cohérente lui
échappe ; parade à décider à l'intégration : l'appli ne reçoit le fichier que par la publication
du moteur, qui le recalcule) ; une donnée fictive importée comme `real` dans `meta/db` porterait
l'étiquette `real` partout. Un refus « mélange de périmètres » n'a pas de périmètre unique :
l'écrivain le refuse (rattachement impossible) ; les modules devront l'écrire par périmètre.

**Dossier de sortie et écriture par paire** (D6) : `--out` obligatoire, chemin résolu, jamais dans
le dépôt (donc ni `meta/db` ni `www/`) ; fichiers existants refusés sans `--remplacer`. Ordre :
deux temporaires synchronisés, journal d'écriture (`.meta-stats[.jeu].ecriture.json`) écrit de
façon atomique, renommage de l'expert puis du publiable, relecture B5, suppression du journal
(point de validation). Une interruption brutale entre les deux renommages laisse le journal : la
publication n'est jamais tenue pour valide ; `recover()` (appelé au début de l'écriture suivante)
termine les renommages si la paire se vérifie, sinon retire les fichiers de cette publication. Si
la relecture B5 elle-même échoue (exception), le journal reste : publication non valide, lecture du
Coach refusée, commande en échec (code 2) ; la reprise relit la paire avant de la valider.

**Contrat de lecture du futur onglet Deck → Coach** (D8, aucune modification de `www/`) :
`reader.lire(lecteur, chemin)` lit `meta-stats.json` seul (jamais le fichier expert), refuse un
journal d'écriture présent, un fichier d'un autre jeu, une forme non canonique, des règles de
lecture différentes du registre, un indicateur bloqué ; puis applique la liste blanche et le
complément obligatoire (`perf.wr` → `perf.pilot_level`). `regles_de_lecture` est tiré du
registre (liste blanche, compléments, statut et niveaux admis, empreinte du registre), sans texte
du cahier ; une liste blanche ne lève aucun blocage : `matchup.ev_observed` reste refusé
(`regle_non_validee`). Restent à décider à l'intégration : emplacement et livraison du fichier
dans l'appli, canal `stable` seul accepté pour les données réelles (D9), écrans et phrases du
Coach.

## Versions

| Niveau | Où | Passage |
|---|---|---|
| Développement | branche locale `meta-engine/etape-1` | travail tâche par tâche |
| Tests | suite complète et contrôle d'intégrité, en local | automatique : un seul échec bloque |
| Prévisualisation | rapport HTML autonome remis pour essai ; commit local après validation du palier | validation explicite |
| Stable | `main`, après validation de l'étape et push autorisé | validation explicite |

Numéro (`meta/engine/version.py`) : `0.2.0-dev`, `0.2.0-preview.N`, `0.2.0` ; le canal (`dev`,
`preview`, `stable`) est déduit du numéro. Empreinte du code : SHA-256 des fichiers Python du
moteur, tests exclus. `python3 -m meta.engine.cli version` affiche les trois. Journal :
`meta/engine/CHANGELOG.md`.

## Ligne de commande

```bash
export META_PSEUDO_KEY='…'                     # secret, 16 caractères minimum
python3 -m meta.engine.cli import tournoi.json --cards www/data/cards.json [--en en.json] [--dry-run]
python3 -m meta.engine.cli reviews             # rapprochements en attente
python3 -m meta.engine.cli decide v_xxx merge --by ctk [--target t_xxx] --note "même tournoi, nom différent"
python3 -m meta.engine.cli decide v_yyy same|distinct --by ctk [--target e_xxx]   # doublon de participation
python3 -m meta.engine.cli decide v_xxx reject --by ctk --note "BO1 erroné"      # import erroné (définitif)
python3 -m meta.engine.cli reject t_xxx --by ctk --reason "événement inexistant"  # tournoi actif isolé
python3 -m meta.engine.cli merges              # fusions appliquées / annulées
python3 -m meta.engine.cli unmerge g_xxx --by ctk --reason "tournois différents"
python3 -m meta.engine.cli pseudo "Nom du joueur"   # affiche le pseudonyme, n'écrit rien
python3 -m meta.engine.cli link p_aaa p_bbb --by ctk --note "même joueur (vérifié)"
python3 -m meta.engine.cli unlink i_xxx --by ctk --reason "erreur"
python3 -m meta.engine.cli disputes [--all]          # contestations ouvertes (ou toutes)
python3 -m meta.engine.cli resolve x_xxx keep|incoming|value --by ctk [--value '{"w":3,"l":1,"d":0}'] [--note "…"]
python3 -m meta.engine.cli population --dataset real # effectifs comptables et motifs d'exclusion
python3 -m meta.engine.cli periods                   # périodes et tournois par période
python3 -m meta.engine.cli upgrade-import ancien.json --out nouveau.json --dataset real --best-of 3 --draws undistinguished
python3 -m meta.engine.cli init-db /tmp/essai --dataset test   # dossier de test, jamais meta/db
python3 -m meta.engine.cli divergences --cards www/data/cards.json
python3 -m meta.engine.cli check --cards www/data/cards.json   # intégrité de meta/db
python3 -m meta.engine.cli version                             # version, canal, empreinte du code
python3 -m meta.engine.cli --db /tmp/demo stats --dataset test --cards www/data/cards.json --out /tmp/sortie [--remplacer]
python3 -m meta.engine.cli report --dataset test --out /tmp/sortie   # rapport HTML des deux fichiers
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
`save()`, phases Swiss / Top Cut, annulation d'une fusion (statut d'avant restauré, demande
rouverte), rejet d'un import erroné (motif, refus, exclusion, non-réactivation, intégrité), version et
empreinte du moteur, clés d'identification, périmètres, mélanges refusés, contrôle avant calcul,
règle de la période inconnue à ses bornes exactes ; palier C : empreintes canoniques, noms et
cloisons des deux fichiers, écriture par paire et reprise après interruption, commandes et
contrôles préalables, jeu de démonstration, rapport, contrat de lecture du Coach, tests
transverses 3 à 6, indépendance des barrières B1 à B5.

La CI (`.github/workflows/meta-engine.yml`) télécharge la vraie base de cartes et **échoue** si
elle est indisponible ; avec `META_REQUIRE_REAL=1`, le test sur la vraie base ne peut pas être
ignoré, et un seul test ignoré fait échouer le job. Le contrôle d'intégrité de `meta/db` est
toujours exécuté.
