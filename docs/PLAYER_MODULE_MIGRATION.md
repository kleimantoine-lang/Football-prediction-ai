# Migration du module Pronostics joueurs

## Statut

Migration préparée pour revue uniquement. Elle n'est exécutée ni par l'application,
ni par les tests Python. Elle ne modifie pas `matches`, `teams` ou
`prediction_history`, et n'importe aucune donnée historique.

## Fichier

- `migrations/20261211_01_player_module.sql`

La migration crée les cinq tables isolées définies dans
`docs/PLAYER_MODULE_BLUEPRINT.md` :
`player_match_stats`, `player_predictions`,
`player_prediction_odds`, `player_prediction_results` et
`player_model_runs`.

Le type des colonnes de liaison `match_id` et `team_id` est lu depuis
les tables existantes afin de conserver la compatibilité avec le schéma
PostgreSQL du projet.

## Principes de stockage

- Les valeurs statistiques restent nullable.
- `raw_values` et `field_status` conservent les valeurs brutes et les états
  `value`, `zero`, `null` ou `missing` produits par l'audit.
- Aucune conversion automatique de NULL en zéro.
- Les observations sont uniques par fournisseur, fixture fournisseur et joueur
  fournisseur.
- Les cotes sont des saisies manuelles Winamax/Betclic.
- Les prédictions restent isolées de l'historique classique.

## Tests statiques

Depuis la racine du dépôt :

```powershell
python -m unittest discover -s tests -p "test_player_module_migration.py" -v
```

Ces tests contrôlent le contrat de la migration, mais ne remplacent pas un test
d'intégration sur une base PostgreSQL jetable.

## Exécution

Aucune commande d'exécution n'est fournie volontairement à cette étape.
Avant toute application locale ou Supabase, il faut :
1. valider le schéma exact des tables `matches` et `teams` ;
2. exécuter les tests statiques et un test d'intégration PostgreSQL ;
3. relire le diff ;
4. obtenir l'accord explicite avant d'exécuter la migration.

L'import des 10 547 observations historiques est une étape séparée et ne fait
pas partie de cette migration.
