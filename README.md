# Football Prediction AI

Application Streamlit d'analyse statistique du football et de probabilités Over/Under et BTTS.

## Architecture actuelle

- Cinq championnats : Premier League, Liga, Serie A, Bundesliga et Ligue 1.
- Base centrale PostgreSQL hébergée sur Supabase.
- Application Streamlit connectée à Supabase via psycopg 3.
- Historique des pronostics et règlement automatique des résultats dans Supabase.
- Synchronisation gratuite des calendriers et scores via les fichiers JSON OpenFootball.
- Workflow GitHub Actions quotidien à 05:15 UTC, avec lancement manuel possible.

Les anciennes bases SQLite ne sont plus utilisées par l'application ni par la synchronisation quotidienne. Les sauvegardes locales éventuelles restent hors du dépôt Git.

## Configuration locale

1. Installer les dépendances :

   ```bash
   pip install streamlit pandas numpy scipy scikit-learn joblib "psycopg[binary]>=3.2,<4"
   ```

2. Dans Supabase, récupérer l'URI de connexion PostgreSQL (par exemple via Connect → Session pooler → URI). Remplacer tout éventuel marqueur de mot de passe par le mot de passe réel de la base. Ne jamais partager cette URI ni la commiter.

3. Créer localement .streamlit/secrets.toml :

   ```toml
   [database]
   url = "URI_POSTGRESQL_PRIVEE"
   ```

   Le fichier est ignoré par Git.

4. Vérifier la connexion en lecture seule :

   ```bash
   python scripts/test_supabase_connection.py
   ```

   Le test affiche le nombre d'équipes, de matchs et de pronostics présents dans Supabase.

5. Lancer l'application :

   ```bash
   streamlit run app/main.py
   ```

## Synchronisation des calendriers et résultats

Le script scripts/sync_fixtures.py importe les rencontres des saisons courante et précédente directement dans Supabase. Il ajoute les matchs à venir, met à jour les scores finaux et évite les doublons en recherchant une rencontre par championnat, date et équipes. Il règle ensuite les pronostics en attente à partir des scores finaux disponibles.

Lancer manuellement :

```bash
python scripts/sync_fixtures.py
```

### GitHub Actions

Le workflow se trouve dans .github/workflows/daily-data-sync.yml.

Dans les paramètres du dépôt GitHub, créer un secret Actions nommé SUPABASE_DB_URL contenant l'URI PostgreSQL privée. Le workflow échoue volontairement si ce secret n'est pas configuré. Il n'écrit plus de base SQLite dans le dépôt.

## Limites de la source gratuite

OpenFootball fournit principalement des calendriers et des scores. Il ne fournit pas de flux live ni de statistiques avancées telles que tirs, possession, xG, blessures ou compositions officielles. Les statistiques affichées par le moteur sont calculées à partir de l'historique des scores stockés dans Supabase. La couverture et la fraîcheur des calendriers dépendent de la publication des fichiers de saison OpenFootball.

Les probabilités sont des estimations statistiques et ne garantissent pas la réussite d'un pari. Le projet ne doit pas présenter une probabilité comme une certitude.
