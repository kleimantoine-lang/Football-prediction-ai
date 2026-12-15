# Football Prediction AI

Application Streamlit d'analyse statistique du football et de probabilités Over/Under et BTTS.

## Architecture

- PostgreSQL local est l'unique base de données de l'application.
- Connexions via psycopg 3.
- Historique des pronostics et règlement automatique stockés dans PostgreSQL local.
- Synchronisation des calendriers et scores à partir des fichiers JSON OpenFootball.
- Les statistiques joueurs sont stockées dans les tables dédiées du même PostgreSQL local.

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

   Ce diagnostic inventorie toutes les tables publiques, leurs colonnes, contraintes, index et volumes exacts. Il démarre une transaction PostgreSQL en lecture seule.

5. Auditer la couverture des calendriers et la cohérence des statuts/scores en lecture seule :

   ```powershell
   python scripts/audit_fixture_coverage.py
   ```

   Ce diagnostic ne modifie aucune donnée et n'effectue aucun appel API.

6. Lancer l'application :

   ```powershell
   streamlit run app/main.py
   ```

La connexion utilise toujours le PostgreSQL local défini dans `.streamlit/secrets.toml`. Aucune variable de sélection de base n'est nécessaire.

## Synchronisation des calendriers et résultats

Le script `scripts/sync_fixtures.py` télécharge les fichiers OpenFootball et écrit les rencontres et scores dans PostgreSQL local.

Lancer manuellement depuis le PC qui héberge PostgreSQL :

```powershell
python scripts/sync_fixtures.py
```

Ce script écrit dans la base locale. Ne le lancer que lorsque PostgreSQL est démarré et que la configuration locale est correcte.

La synchronisation planifiée depuis un runner GitHub hébergé a été retirée : un runner distant ne peut pas accéder au serveur PostgreSQL installé sur ce PC. Une automatisation future devra s'exécuter sur cette machine.

## API-Football et protection du quota

Les appels API-Football passent par un client commun et un compteur PostgreSQL local partagé. Le budget interne est limité à 90 requêtes par jour UTC et 8 requêtes sur toute fenêtre glissante de 60 secondes, afin de garder une marge sur le forfait gratuit.

Avant le premier appel :
1. Appliquer `scripts/migrations/001_api_request_usage.sql` sur PostgreSQL local.
2. Ajouter la clé dans le fichier privé `.streamlit/secrets.toml` :

   ```toml
   [api]
   API_FOOTBALL_KEY = "CLE_API_PRIVEE"
   ```

3. Initialiser le compteur avec le quota réellement consommé aujourd'hui :

   ```powershell
   python scripts/init_api_quota.py --used-today 12
   python scripts/show_api_quota.py
   ```

   Remplacer `12` par le nombre réel de requêtes déjà utilisées pendant la journée UTC.

Les scripts d'audit joueurs et le test API partagent ces compteurs. Les appels échoués sont également comptés. Ils refusent de fonctionner si la base PostgreSQL locale ou le compteur ne sont pas correctement configurés.

Détails : `docs/API_FOOTBALL_QUOTA.md`. Ne jamais lancer des appels API-Football directs en dehors de `src.api.football.api_get()`.

## Limites de la source gratuite

OpenFootball fournit principalement des calendriers et des scores. Il ne fournit pas de flux live ni de statistiques avancées telles que tirs, possession, xG, blessures ou compositions officielles. La couverture et la fraîcheur des calendriers dépendent de la publication des fichiers de saison OpenFootball.

Les probabilités sont des estimations statistiques et ne garantissent pas la réussite d'un pari.
