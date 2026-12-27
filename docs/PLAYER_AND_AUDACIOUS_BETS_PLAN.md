# Feuille de route — Paris Audacieux

## Périmètre retenu

La rubrique analyse un match choisi par l'utilisateur et se limite à trois marchés :
- **Buts** : marché actuellement alimenté par le modèle de buts calibré.
- **Cartons** : à construire lorsque des statistiques historiques fiables par match seront disponibles.
- **Tirs** : à construire après validation de la couverture et du sens des valeurs manquantes.

Les marchés Passes et Corners ne font pas partie de cette rubrique. Le module de pronostics joueurs est indépendant et n'est pas modifié par cette feuille de route.

## Fonctionnement actuel

1. Choisir une rencontre à venir dans PostgreSQL local.
2. Choisir Buts, Cartons ou Tirs.
3. Générer les scénarios de buts uniquement si un calibrateur ajusté existe pour le championnat et le marché.
4. Classer les scénarios de la probabilité la plus faible à la plus élevée (cote juste théorique la plus élevée en premier).
5. Afficher la probabilité modèle, la probabilité estimée de perte, la cote juste indicative et les limites des données.
6. Saisir manuellement les cotes réellement vues chez Winamax et/ou Betclic pour comparer les prix.

Les cotes saisies dans l'interface sont temporaires à la session : elles ne sont pas encore enregistrées dans un historique dédié.

## Calculs de cote et de valeur

Pour une probabilité modèle calibrée p et une cote décimale bookmaker c :
- **Cote juste indicative** : 1 / p.
- **Probabilité implicite brute de la cote** : 1 / c.
- **Écart de probabilité brut** : p - (1 / c).
- **EV théorique par unité misée** : (p * c) - 1.

Une EV positive signifie uniquement que la cote saisie est supérieure à la cote juste calculée par le modèle. Ce n'est pas une preuve de rentabilité : l'incertitude du modèle, l'erreur de calibration, les limites des données et la marge bookmaker ne sont pas corrigées par cette formule. Il ne faut donc pas présenter une EV positive comme une « value sûre ».

Le niveau de risque affiché décrit la probabilité estimée que l'événement ne se produise pas. Il ne mesure pas l'incertitude du modèle ni la qualité des données. La couverture historique est affichée séparément.

## État des données connu

- **Buts** : le moteur existant calcule des probabilités à partir des résultats historiques et des calibrateurs. Les calibrateurs doivent être ajustés pour le championnat et le marché concernés ; une probabilité brute ne doit pas être présentée comme calibrée.
- **Cartons** : le schéma historique actuellement utilisé ne contient pas de statistiques de cartons. Aucun pronostic ne doit être fabriqué.
- **Tirs** : des statistiques joueurs existent, mais leur couverture est incomplète. Les valeurs NULL restent inconnues et ne sont jamais transformées en zéro.

Le script scripts/audit_audacious_markets.py effectue un contrôle en lecture seule du schéma local et de la couverture des tirs. Il n'écrit rien en base et n'appelle aucune API.

## Limites fonctionnelles actuelles

- Pas de modèles calibrés validés pour les cartons, tirs, buteurs ou passes décisives.
- Pas de marchés 1N2 ou scores exacts dans cette rubrique audacieuse : leurs probabilités ne sont pas encore calibrées/validées pour ce cas d'usage.
- Pas de paris combinés : les dépendances entre événements ne sont pas modélisées.
- Pas de récupération automatique des cotes bookmaker.
- Pas d'enregistrement permanent des cotes saisies, des propositions audacieuses ou de leur règlement dans un historique dédié.
- Pas de preuve de ROI positif : la validation de calibration des marchés de buts ne prouve pas une rentabilité bookmaker.

## Étapes

1. **Buts** — comparer les cotes saisies à la probabilité calibrée, afficher EV théorique et limites, puis réaliser un backtest de stratégie avec cotes historiques horodatées avant toute conclusion de rentabilité.
2. **Cartons** — identifier une source historique fiable, puis auditer les volumes et les valeurs manquantes avant de construire un modèle.
3. **Tirs** — mesurer la couverture exploitable et déterminer si les données permettent des statistiques d'équipe pré-match. Ne pas utiliser les statistiques du match sélectionné comme variables pré-match.
4. **Évaluation** — tester chronologiquement chaque modèle sur des matchs postérieurs à sa période d'entraînement ; comparer à des références simples ; publier Brier, Log Loss, calibration, effectifs et incertitude.
5. **Suivi** — concevoir ensuite un historique dédié des propositions, des cotes horodatées et des résultats réels, isolé de prediction_history.
6. **Combinaisons** — ne les envisager qu'après estimation des probabilités conjointes, et non en multipliant naïvement des probabilités d'événements corrélés.

## Garde-fous

- PostgreSQL local uniquement.
- Aucune modification des données existantes ni des tables matches et prediction_history.
- Aucun appel API-Football sans autorisation explicite.
- Aucune probabilité pour un marché non validé.
- Aucun zéro de remplacement pour une valeur NULL.
- Aucune cote bookmaker inventée et aucune promesse de gain.
- Ne pas afficher artificiellement 20 propositions si moins de scénarios passent les contrôles.
- Une EV positive n'est jamais présentée comme une garantie ni comme une preuve de rentabilité.

Cette feuille de route décrit le périmètre produit ; elle ne constitue pas une validation des modèles cartons ou tirs ni une preuve de rentabilité.
