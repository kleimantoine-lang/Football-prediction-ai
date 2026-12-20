# Moteur de prédiction simple

## Modèle utilisé

La première version repose sur les scores historiques des équipes et une loi de Poisson indépendante pour les buts à domicile et à l'extérieur.

Le moteur existant calcule les buts attendus (`lambda_home` et `lambda_away`) à partir :
- des derniers matchs de chaque équipe dans la compétition ;
- de la performance au même emplacement (domicile ou extérieur) ;
- d'une pondération entre contexte domicile/extérieur et forme générale ;
- de moyennes de buts du championnat.

Dans l'application, `RECENT_MATCHES` est réglé à 20. Le moteur exige au minimum 5 matchs récents par équipe, 3 matchs dans le contexte domicile/extérieur et 30 matchs de championnat. Les matchs sont filtrés avant la date du match à prédire pour éviter d'utiliser son résultat ou des résultats ultérieurs.

## Sorties

À partir des deux buts attendus, la loi de Poisson produit :
- victoire domicile, match nul, victoire extérieure (1N2) ;
- Over 1,5, Over 2,5 et Over 3,5 ;
- BTTS ;
- les cinq scores exacts les plus probables.

Les probabilités 1N2 et les scores exacts sont des sorties brutes du modèle. Les marchés Over et BTTS peuvent être calibrés si un calibrateur correspondant est disponible. En l'absence de registre de calibration, le moteur reste utilisable et conserve les probabilités brutes.

## Données et limites

- Le moteur utilise uniquement les scores de `matches` et les identifiants d'équipes.
- Les statistiques individuelles des joueurs ne sont pas utilisées dans cette version.
- Les matchs sans score final ne sont pas utilisés.
- Les valeurs inconnues ne sont jamais transformées en zéro.
- Le modèle suppose une indépendance entre les buts des deux équipes et ne tient pas encore compte des compositions, blessures, cartons, xG ou cotes.
- Les probabilités sont des estimations expérimentales, pas des garanties de résultat ou de gain.

## Tests

Lancer les tests unitaires :

```powershell
python -m unittest tests.test_simple_prediction_markets -v
```
