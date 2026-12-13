# Nettoyage du dépôt — inventaire

## Objectif

Clarifier le dépôt après l'abandon de l'ancienne architecture SQLite / base distante et éviter de supprimer des éléments encore utiles à l'application PostgreSQL locale.

## Nettoyage effectué sur cette branche

- Suppression de `src/ui/upcoming_matches_before_repair.py.bak` : ancienne sauvegarde d'un écran, non importée par l'application.
- Suppression de `scripts/scripts/inspect_team_names.py` : copie imbriquée et redondante de `scripts/inspect_team_names.py`.
- Suppression de `ntent .gitignore -Tail 8` : fichier accidentel contenant une sortie de diff Git, pas un composant du projet.
- Suppression de `scripts/backup_supabase.py` : outil de sauvegarde d'une ancienne configuration distante.
- Suppression de `scripts/migrate_sqlite_to_supabase.py` : migration ponctuelle depuis l'ancienne base SQLite vers l'ancienne architecture distante.
- Renommage de `scripts/validate_calibrators_supabase.py` en `scripts/validate_calibrators.py` : le script valide les calibrateurs sur PostgreSQL local et compare le registre actif au registre candidat ; son ancien nom était trompeur.
- Retrait de 20 anciens scripts qui ouvraient directement `data/database/football.db` avec `sqlite3` : anciens audits, diagnostics d'équipes, opérations de fusion SQLite et évaluations de modèles. Ils ne sont plus proposés comme outils actifs dans `scripts/`. Leur contenu reste récupérable dans l'historique Git antérieur au nettoyage.
- Suppression des modules historiques `src/database/db.py`, `src/statistics/match_comparison.py` et `src/statistics/team_analysis.py`, qui ouvraient eux aussi directement l'ancienne base SQLite. L'application utilise les modules PostgreSQL et le moteur actuel ; ces anciens modules n'étaient pas référencés par les recherches d'import.
- Ajout de `archive/legacy_sqlite/README.md` pour expliquer pourquoi ces scripts ne doivent pas être réutilisés tels quels. Tout besoin fonctionnel doit être porté vers PostgreSQL et testé avant réintroduction.
- Ajout de `scripts/audit_postgres_database.py` : inventaire en lecture seule de toutes les tables publiques, colonnes, contraintes, index et volumes exacts. La transaction est explicitement placée en `READ ONLY`.
- Mise à jour du README pour documenter la commande d'audit PostgreSQL.

## Éléments volontairement conservés

- `src/api/`, `scripts/init_api_quota.py`, `scripts/show_api_quota.py`, `scripts/migrations/001_api_request_usage.sql` et leur documentation : ces fichiers forment encore un ensemble cohérent de client API et de quota. Aucun appel API n'est lancé par ce nettoyage.
- `data/player_data_audit/`, `data/player_event_audit/` et `reports/` : éléments de preuve et résultats d'audits utiles pour comprendre la qualité des données importées.
- `models/calibrators/` et ses fichiers de sauvegarde : ne pas supprimer de registre historique sans avoir comparé les empreintes, les dates et les performances.
- `models/calibrators_candidate/registry.joblib` : conservé car `scripts/validate_calibrators.py` le charge pour comparer le registre candidat au registre actif. Même si les deux fichiers ont actuellement la même empreinte Git, le chemin candidat fait partie du protocole de validation.
- Les scripts PostgreSQL d'audit, d'import et de diagnostic encore utilisés restent dans `scripts/`.

## Points restant à contrôler

1. Vérifier les artefacts de calibration et décider séparément du sort des sauvegardes historiques, sans toucher au registre actif.
2. Examiner les fichiers volumineux de données et de rapports pour décider s'ils doivent rester versionnés ou être stockés ailleurs.
3. Contrôler les migrations et la documentation par rapport au schéma PostgreSQL local réellement installé.
4. Exécuter les tests CI et les contrôles locaux avant toute fusion.

## Limites

Ce nettoyage ne modifie aucune donnée PostgreSQL, aucun modèle actif, aucune clé API ni aucun historique de pronostics. Les suppressions concernent des fichiers de sauvegarde, copies, artefacts accidentels, scripts d'ancienne migration distante et anciens outils explicitement liés à SQLite.

La CI doit être verte sur le dernier commit et l'application doit être testée sur l'environnement local de développement avant fusion. Le fait qu'un script ait été retiré du répertoire actif ne signifie pas que son ancienne logique a été réécrite pour PostgreSQL.
