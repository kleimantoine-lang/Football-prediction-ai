# Scripts historiques SQLite

Ce dossier documente le retrait des anciens scripts qui ciblaient `data/database/football.db` via `sqlite3`. Cette base SQLite n'est plus la base active du projet : l'application utilise PostgreSQL local.

Les scripts de diagnostic, de fusion et d'évaluation qui dépendaient de SQLite ont été retirés de `scripts/` pour éviter leur exécution accidentelle contre une ancienne base ou leur confusion avec les outils PostgreSQL actuels. Leur contenu reste récupérable dans l'historique Git antérieur à ce nettoyage.

Ne pas réintroduire ces scripts comme outils actifs sans les porter explicitement vers PostgreSQL, vérifier leurs requêtes et ajouter des tests. Les opérations de fusion/import doivent rester séparées et nécessiter une validation explicite.

Les outils PostgreSQL actuels et audits de données joueurs restent dans `scripts/`.
