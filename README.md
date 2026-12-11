# Football Prediction AI

Application Streamlit d'analyse statistique du football et de probabilités Over/Under et BTTS.

## Architecture actuelle

- Cinq championnats : Premier League, Liga, Serie A, Bundesliga et Ligue 1.
- Base PostgreSQL sélectionnable : Supabase ou PostgreSQL local.
- Application Streamlit connectée via psycopg 3.
- Historique des pronostics et règlement automatique dans la base sélectionnée.
- Synchronisation gratuite des calendriers et scores via les fichiers JSON OpenFootball.
- Workflow GitHub Actions quotidien à 05:15 UTC, avec lancement manuel possible. Le workflow hébergé utilise Supabase ; il ne synchronise pas une base PostgreSQL installée sur le PC local.

Les anciennes bases SQLite ne sont plus utilisées par l'application ni par la synchronisation quotidienne. Les sauvegardes locales éventuelles restent hors du dépôt Git.

## Configuration locale

1. Installer les dépendances :

   ```bash
   pip install streamlit pandas numpy scipy scikit-learn joblib "psycopg[binary]>=3.2,<4"
   ```

2. Créer localement `.streamlit/secrets.toml`. Pour Supabase :

   ```toml
   [database]
   target = "supabase"
   url = "URI_POSTGRESQL_PRIVEE"
   ```

   Le fichier est ignoré par Git. Ne jamais partager ni commiter l'URI privée.

3. Pour sélectionner un PostgreSQL local, utiliser la même section avec :

   ```toml
   [database]
   target = "local"

   [database.local]
   host = "localhost"
   port = 5432
   dbname = "football_prediction"
   user = "postgres"
   password = "MOT_DE_PASSE_LOCAL"
   ```

   Adapter les paramètres aux identifiants réellement configurés sur la machine. Une variable d'environnement `DATABASE_TARGET=local` ou `DATABASE_TARGET=supabase` prend priorité sur `database.target`.

4. Vérifier la connexion en lecture seule :

   ```bash
   python -c "from src.database.postgres import check_database; print(check_database())"
   ```

   La commande affiche le nombre d'équipes, de matchs et de pronostics ainsi que les tables détectées, sans modifier les données.

5. Lancer l'application :

   ```bash
   streamlit run app/main.py
   ```

## Synchronisation des calendriers et résultats

Le script `scripts/sync_fixtures.py` importe les rencontres des saisons courante et précédente dans la base PostgreSQL sélectionnée par `DATABASE_TARGET` ou `[database].target`. Il ajoute les matchs à venir, met à jour les scores finaux et évite les doublons en recherchant une rencontre par championnat, date et équipes. Il règle ensuite les pronostics en attente à partir des scores finaux disponibles.

Lancer manuellement :

```bash
python scripts/sync_fixtures.py
```

Attention : ce script écrit dans la base sélectionnée. Vérifier la cible avant de l'exécuter.

### GitHub Actions

Le workflow se trouve dans `.github/workflows/daily-data-sync.yml`. Dans GitHub Actions, le job utilise le secret `SUPABASE_DB_URL` et synchronise Supabase. Il ne peut pas accéder au PostgreSQL local installé sur le PC.

Dans les paramètres du dépôt GitHub, créer un secret Actions nommé `SUPABASE_DB_URL` contenant l'URI PostgreSQL privée. Le workflow échoue volontairement si ce secret n'est pas configuré.

## API-Football et protection du quota

Les appels API-Football passent par un client commun et un compteur PostgreSQL local partagé. Le budget interne est limité à 90 requêtes par jour UTC et 8 requêtes sur toute fenêtre glissante de 60 secondes, afin de garder une marge sur le forfait gratuit (100 par jour et 10 par minute). Les en-têtes API-Football permettent aussi de rapprocher le compteur local du quota réellement consommé.

Avant le premier appel :
1. Appliquer `scripts/migrations/001_api_request_usage.sql` sur la base PostgreSQL locale.
2. Ajouter la clé dans le fichier privé `.streamlit/secrets.toml` :

   ```toml
   [api]
   API_FOOTBALL_KEY = "CLE_API_PRIVEE"
   ```

3. Consulter le quota déjà consommé aujourd'hui dans le tableau de bord API-Football, puis initialiser le compteur avec cette valeur :

   ```powershell
   python scripts/init_api_quota.py --used-today 12
   python scripts/show_api_quota.py
   ```

   Remplacer `12` par le nombre réel de requêtes déjà utilisées pendant la journée UTC. En cas de doute, attendre le prochain jour UTC et initialiser avec `--used-today 0`.

Les scripts d'audit joueurs et le test API partagent ces compteurs. Les appels échoués sont également comptés. Ils refusent de fonctionner si la base active n'est pas PostgreSQL local ou si le compteur n'est pas initialisé.

Détails : `docs/API_FOOTBALL_QUOTA.md`. Ne jamais lancer des appels API-Football directs en dehors de `src.api.football.api_get()`.

## Limites de la source gratuite

OpenFootball fournit principalement des calendriers et des scores. Il ne fournit pas de flux live ni de statistiques avancées telles que tirs, possession, xG, blessures ou compositions officielles. Les statistiques affichées par le moteur sont calculées à partir de l'historique des scores stockés dans PostgreSQL. La couverture et la fraîcheur des calendriers dépendent de la publication des fichiers de saison OpenFootball.

Les probabilités sont des estimations statistiques et ne garantissent pas la réussite d'un pari. Le projet ne doit pas présenter une probabilité comme une certitude.
