# Football Prediction AI

Application Streamlit d'analyse statistique du football et de probabilités Over/Under et BTTS.

## Configuration actuelle

- Cinq championnats : Premier League, Liga, Serie A, Bundesliga et Ligue 1.
- Base locale SQLite : `data/database/football.db`.
- Moteur statistique existant et probabilités calibrées.
- Synchronisation gratuite des calendriers et scores via les fichiers JSON OpenFootball.
- Workflow GitHub Actions quotidien à 05:15 UTC, avec lancement manuel possible.

## Synchronisation des données

Le script `scripts/sync_fixtures.py` importe les rencontres des saisons courante et précédente. Il ajoute les matchs à venir, met à jour les scores finaux lorsqu'ils sont publiés et évite les doublons en recherchant une rencontre par championnat, date et équipes.

Lancer manuellement :

```bash
python scripts/sync_fixtures.py
```

Le workflow se trouve dans `.github/workflows/daily-data-sync.yml`. Dans GitHub, vérifier que les Actions sont autorisées et que le paramètre **Workflow permissions** permet aux workflows de lire et d'écrire dans le dépôt. Le workflow commite la base SQLite mise à jour dans Git.

## Connexion Supabase (étape préparatoire)

Le dépôt contient un connecteur PostgreSQL et un test de lecture seule. **L'application Streamlit et la synchronisation quotidienne utilisent encore SQLite à ce stade** : ne supprime pas la base locale.

1. Installer le pilote PostgreSQL :

   ```bash
   pip install "psycopg[binary]>=3.2,<4"
   ```

2. Dans Supabase, ouvrir **Project Settings → Database** et copier la chaîne de connexion PostgreSQL (URI). Ne la partage pas et ne la colle jamais dans un fichier suivi par Git.
3. Créer localement `.streamlit/secrets.toml` (ce fichier est ignoré par Git) avec :

   ```toml
   [database]
   url = "COLLER_ICI_L_URI_POSTGRESQL_PRIVEE"
   ```

4. Depuis la racine du projet, lancer le test en lecture seule :

   ```bash
   python scripts/test_supabase_connection.py
   ```

Le test affiche les nombres de lignes dans `teams`, `matches` et `prediction_history`. Il ne modifie aucune donnée. La clé `service_role` / clé secrète Supabase n'est pas nécessaire pour ce test PostgreSQL direct ; utilise uniquement les identifiants de connexion de base de données fournis par Supabase et garde-les privés.

## Limites de la source gratuite

OpenFootball fournit principalement des calendriers et des scores. Il ne fournit pas de flux live ni de statistiques avancées telles que tirs, possession, xG, blessures ou compositions officielles. Les statistiques affichées par le moteur sont calculées à partir de l'historique des scores stockés localement. La couverture et la fraîcheur des calendriers dépendent de la publication des fichiers de saison OpenFootball.

Les probabilités sont des estimations statistiques et ne garantissent pas la réussite d'un pari. Le projet ne doit pas présenter une probabilité comme une certitude.

## Démarrage

Installer les dépendances utilisées par l'application :

```bash
pip install streamlit pandas numpy scipy scikit-learn joblib "psycopg[binary]>=3.2,<4"
streamlit run app/main.py
```
