# Football Prediction AI

Application Streamlit d'analyse statistique du football et de probabilités sur les marchés de buts Over/Under et BTTS.

## Architecture

- PostgreSQL local est l'unique base de données de l'application.
- Connexions via psycopg 3.
- Historique des pronostics et règlement des résultats stockés dans PostgreSQL local.
- Calendriers et scores de la saison 2026/27 synchronisés depuis Open-Matchday pour cinq championnats.
- Les statistiques joueurs sont stockées dans des tables dédiées du même PostgreSQL local.

Aucune base distante n'est utilisée par l'application.

## Configuration locale

1. Installer les dépendances :

   ```bash
   pip install streamlit pandas numpy scipy scikit-learn joblib "psycopg[binary]>=3.2,<4"
   ```

2. Créer le fichier privé `.streamlit/secrets.toml` :

   ```toml
   [database.local]
   host = "localhost"
   port = 5432
   dbname = "football_prediction"
   user = "postgres"
   password = "MOT_DE_PASSE_LOCAL"
   ```

   Adapter les identifiants aux paramètres réellement configurés sur la machine. Ce fichier ne doit jamais être commité.

3. Vérifier la connexion en lecture seule :

   ```powershell
   python -c "from src.database.postgres import check_database; print(check_database())"
   ```

4. Auditer le schéma et les volumes PostgreSQL en lecture seule :

   ```powershell
   python scripts/audit_postgres_database.py
   ```

5. Auditer la couverture des calendriers et la cohérence des statuts/scores en lecture seule :

   ```powershell
   python scripts/audit_fixture_coverage.py
   ```

6. Lancer l'application :

   ```powershell
   streamlit run app/main.py
   ```

La connexion utilise toujours le PostgreSQL local défini dans `.streamlit/secrets.toml`. Aucune variable de sélection de base n'est nécessaire.

## Synchronisation des calendriers et résultats

La source actuelle pour la saison 2026/27 est Open-Matchday, pour Premier League, Liga, Serie A, Bundesliga et Ligue 1.

Le point d'entrée `scripts/sync_fixtures.py` délègue à `scripts/open_matchday_sync.py`.

**Par sécurité, une exécution sans argument effectue uniquement une simulation (dry-run).** Elle télécharge et valide les dix CSV, compare les rencontres avec PostgreSQL et affiche les insertions, mises à jour et conflits éventuels, sans écrire dans la base.

Depuis PowerShell, à la racine du dépôt :

```powershell
.\.venv\Scripts\python.exe .\scripts\sync_fixtures.py
```

Après examen du résultat et sauvegarde de PostgreSQL, l'application réelle se fait explicitement avec :

```powershell
.\.venv\Scripts\python.exe .\scripts\sync_fixtures.py --apply
```

Le mode `--apply` écrit les calendriers et scores dans PostgreSQL, puis génère les prédictions manquantes éligibles. Les matchs du jour ne sont pas inclus dans la génération automatique, car l'heure de coup d'envoi n'est pas stockée dans PostgreSQL.

La tâche Windows quotidienne est configurée pour s'exécuter à 06:15, heure locale. Le PC doit être allumé et connecté à Internet. Détails : `docs/LOCAL_DAILY_SYNC.md`.

L'audit préalable est strictement en lecture seule :

```powershell
.\.venv\Scripts\python.exe .\scripts\audit_open_matchday.py
```

Aucun compte, clé ou quota API-Football n'est nécessaire pour cette synchronisation Open-Matchday.

## API-Football et protection du quota

API-Football reste distinct de la synchronisation des calendriers Open-Matchday. Les appels qui l'utilisent passent par un client commun et un compteur PostgreSQL local partagé. Le budget interne est limité à 90 requêtes par jour UTC et 8 requêtes sur toute fenêtre glissante de 60 secondes.

Avant tout appel, appliquer `scripts/migrations/001_api_request_usage.sql` sur PostgreSQL local, configurer la clé privée dans `.streamlit/secrets.toml` sous `[api]`, puis initialiser le compteur avec le quota réellement consommé.

Détails : `docs/API_FOOTBALL_QUOTA.md`. Ne jamais lancer des appels API-Football directs en dehors de `src.api.football.api_get()`.

## Limites de la source de calendrier

Open-Matchday fournit des calendriers et des scores pour les compétitions couvertes. La source ne fournit pas de flux live ni de statistiques avancées telles que tirs, possession, xG, blessures ou compositions officielles. La synchronisation actuelle est limitée à la saison 2026/27 et aux cinq championnats indiqués.

Les probabilités sont des estimations statistiques et ne garantissent ni le résultat ni la rentabilité d'un pari.
