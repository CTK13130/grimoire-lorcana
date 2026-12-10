"""Socle statistique commun (étape 1 du cahier des charges, révision 84).

Les modules ne lisent jamais meta/db directement : ils passent par la population filtrée
(population.py) puis par ce socle, qui contrôle les données avant tout calcul, attribue à chaque
enregistrement compté ses clés (keys.py) et son périmètre (scope.py), et refuse tout mélange de
périmètres non pondéré. Ce paquet ne calcule aucune statistique de module.
"""
