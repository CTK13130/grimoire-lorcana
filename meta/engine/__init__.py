"""Lorcana Meta Engine — base de connaissances compétitives du Coach Lorcana.

Moteur indépendant de l'interface. Il lit la base de cartes existante (en lecture seule),
stocke les données brutes dans meta/db/ et produira meta-stats.json (étape 2).

Modules :
  store     stockage JSONL de meta/db/ (tri stable, écriture atomique)
  sources   registre des sources et contrôle des conditions d'utilisation
  cards     index de cartes (identifiants originaux, ckey, lecture des decklists)
  pseudo    pseudonymisation des joueurs
  dedup     rapprochement des tournois (certain / probable / incertain) et empreintes de decks
  matches   modèle des résultats de matchs
  records   opérations élémentaires partagées (matchs, empreintes)
  identities équivalences de pseudonymes validées à la main
  merge     fusions journalisées et annulation
  integrity contrôle d'intégrité de meta/db
  decks     validation des decklists (reçue / complète / conforme)
  disputes  données contestées et leur résolution
  population données comptables pour les analyses (aucun calcul statistique)
  importer  import normalisé d'un fichier de tournoi
  review    file de validation manuelle
  cli       ligne de commande (python3 -m meta.engine.cli)
"""

ENGINE_VERSION = "0.3.0"
