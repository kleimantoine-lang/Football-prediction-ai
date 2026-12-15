# Audit de couverture des matchs

Lancer depuis la racine du dépôt, avec PostgreSQL local démarré :

~~~powershell
python scripts/audit_fixture_coverage.py
~~~

Ce diagnostic est strictement en lecture seule : il ouvre une transaction PostgreSQL READ ONLY et ne fait aucun appel réseau/API.

Il présente, par compétition :
- le nombre de matchs et la période couverte ;
- le nombre de matchs terminés et non terminés ;
- les matchs passés qui ne sont pas marqués terminés ;
- les matchs non terminés dans les 30 prochains jours ;
- les incohérences entre statut et scores.

Il contrôle également les groupes de doublons, les rencontres où une équipe joue contre elle-même, les volumes des tables de prédictions/statistiques joueurs et l'état du compteur API-Football du jour lorsqu'il existe.

Les matchs passés non terminés sont des éléments à examiner, pas automatiquement des erreurs : certains calendriers peuvent contenir des reports ou des rencontres annulées. Le script ne corrige jamais les données.
