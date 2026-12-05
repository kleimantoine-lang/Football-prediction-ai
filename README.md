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

## Limites de la source gratuite

OpenFootball fournit principalement des calendriers et des scores. Il ne fournit pas de flux live ni de statistiques avancées telles que tirs, possession, xG, blessures ou compositions officielles. Les statistiques affichées par le moteur sont calculées à partir de l'historique des scores stockés localement. La couverture et la fraîcheur des calendriers dépendent de la publication des fichiers de saison OpenFootball.

Les probabilités sont des estimations statistiques et ne garantissent pas la réussite d'un pari. Le projet ne doit pas présenter une probabilité comme une certitude.

## Démarrage

Installer les dépendances utilisées par l'application :

```bash
pip install streamlit pandas numpy scipy scikit-learn joblib
streamlit run app/main.py
```
