# Feuille de route — Paris Audacieux

## Périmètre retenu

La rubrique analyse un match choisi par l'utilisateur et se limite à trois marchés :
- **Buts** : marché actuellement alimenté par le modèle de buts calibré.
- **Cartons** : à construire lorsque des statistiques historiques fiables par match seront disponibles.
- **Tirs** : à construire après validation de la couverture et du sens des valeurs manquantes.

Les marchés Passes et Corners ne font pas partie de cette rubrique. Le module de pronostics joueurs est indépendant et n'est pas modifié par cette feuille de route.

## Fonctionnement attendu

1. Choisir une rencontre à venir dans PostgreSQL local.
2. Choisir Buts, Cartons ou Tirs.
3. Générer les scénarios uniquement si le marché dispose d'un modèle validé.
4. Classer les scénarios les plus risqués en premier, sans présenter une cote théorique comme une cote bookmaker.
5. Afficher les raisons, les limites des données et la couverture historique.

## État des données connu

- **Buts** : le moteur existant calcule des probabilités à partir des résultats historiques et des calibrateurs.
- **Cartons** : le schéma historique actuellement utilisé ne contient pas de statistiques de cartons. Aucun pronostic ne doit être fabriqué.
- **Tirs** : des statistiques joueurs existent, mais leur couverture est incomplète. Les valeurs NULL restent inconnues et ne sont jamais transformées en zéro.

Le script `scripts/audit_audacious_markets.py` effectue un contrôle en lecture seule du schéma local et de la couverture des tirs. Il n'écrit rien en base et n'appelle aucune API.

## Étapes

1. **Buts** — vérifier les scénarios proposés, la calibration et l'affichage des limites.
2. **Cartons** — identifier une source historique fiable, puis auditer les volumes et les valeurs manquantes avant de construire un modèle.
3. **Tirs** — mesurer la couverture exploitable et déterminer si les données permettent des statistiques d'équipe pré-match. Ne pas utiliser les statistiques du match sélectionné comme variables pré-match.
4. **Évaluation** — tester chronologiquement chaque modèle sur des matchs postérieurs à sa période d'entraînement.
5. **Suivi** — ajouter ensuite l'enregistrement des propositions et de leurs résultats réels, sans inventer de cotes.

## Garde-fous

- PostgreSQL local uniquement.
- Aucune modification des données existantes ni des tables `matches` et `prediction_history`.
- Aucun appel API-Football sans autorisation explicite.
- Aucune probabilité pour un marché non validé.
- Aucun zéro de remplacement pour une valeur NULL.
- Aucune cote bookmaker inventée et aucune promesse de gain.
- Ne pas afficher artificiellement 20 propositions si moins de scénarios passent les contrôles.

Cette feuille de route décrit le périmètre produit ; elle ne constitue pas une validation des modèles cartons ou tirs.
