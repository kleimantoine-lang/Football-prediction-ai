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

## Éléments volontairement conservés

- `src/api/`, `scripts/init_api_quota.py`, `scripts/show_api_quota.py`, `scripts/migrations/001_api_request_usage.sql` et leur documentation : ces fichiers forment encore un ensemble cohérent de client API et de quota. Aucun appel API n'est lancé par ce nettoyage.
- `data/player_data_audit/`, `data/player_event_audit/` et `reports/` : éléments de preuve et résultats d'audits utiles pour comprendre la qualité des données importées.
- `models/calibrators/` et ses fichiers de sauvegarde : ne pas supprimer de registre historique sans avoir comparé les empreintes, les dates et les performances.
- Les scripts ponctuels de rapprochement / correction d'équipes : ils peuvent documenter des corrections historiques. Leur suppression nécessite de vérifier qu'ils ne sont pas la seule trace des opérations.
- Les scripts SQLite d'audit : ils sont probablement obsolètes pour la base active, mais doivent être examinés et éventuellement remplacés par des audits PostgreSQL avant suppression définitive.

## À examiner lors d'une seconde passe

1. Vérifier les références et usages de tous les scripts d'audit et de maintenance.
2. Distinguer les scripts PostgreSQL actifs des anciens scripts SQLite.
3. Vérifier les registres de calibration actifs et leurs sauvegardes avant d'archiver ou supprimer des artefacts.
4. Déterminer si les exports JSONL volumineux doivent rester dans Git ou être archivés hors du dépôt.
5. Contrôler la documentation et les migrations pour confirmer qu'elles correspondent au schéma PostgreSQL local réellement installé.

## Limites

Ce nettoyage ne modifie aucune donnée PostgreSQL, aucun modèle actif, aucune clé API ni aucun historique de pronostics. Les suppressions sont limitées aux fichiers identifiés comme sauvegardes, copies, artefacts accidentels ou outils explicitement liés à l'ancienne migration distante.

La validation complète doit encore être faite par CI et sur l'environnement local de développement avant fusion.
