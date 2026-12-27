# Feuille de route — Paris Audacieux (marchés de buts uniquement)

## Périmètre retenu

La rubrique Paris Audacieux se concentre exclusivement sur quatre marchés :
- **Over 1.5 buts** : au moins 2 buts dans le match.
- **Over 2.5 buts** : au moins 3 buts dans le match.
- **Over 3.5 buts** : au moins 4 buts dans le match.
- **BTTS** : les deux équipes marquent au moins un but.

Les marchés cartons et tirs sont hors périmètre : aucun sélecteur, diagnostic, calcul ou affichage associé ne doit subsister dans cette rubrique. Le module indépendant de pronostics joueurs n'est pas modifié.

## Fonctionnement

1. Choisir une rencontre à venir dans PostgreSQL local.
2. Générer les probabilités des marchés de buts disponibles.
3. Ne conserver que les probabilités pour lesquelles un calibrateur ajusté existe pour le championnat et le marché exacts.
4. Classer les scénarios de la probabilité la plus faible à la plus élevée (cote juste théorique la plus élevée en premier).
5. Afficher la probabilité modèle, la probabilité estimée de perte, la cote juste indicative et la couverture historique.
6. Saisir manuellement les cotes réellement vues chez Winamax et/ou Betclic pour comparer les prix.

Les cotes saisies dans l'interface sont temporaires à la session : elles ne sont pas enregistrées dans un historique dédié.

## Calculs

Pour une probabilité modèle calibrée p et une cote décimale bookmaker c :
- **Cote juste indicative** : 1 / p.
- **Probabilité implicite brute de la cote** : 1 / c.
- **Écart de probabilité brut** : p - (1 / c).
- **EV théorique par unité misée** : (p * c) - 1.

Une EV positive signifie uniquement que la cote saisie est supérieure à la cote juste calculée par le modèle. Ce n'est pas une preuve de rentabilité : l'incertitude du modèle, l'erreur de calibration et la marge bookmaker ne sont pas corrigées par cette formule.

Le niveau de risque affiché décrit la probabilité estimée que l'événement ne se produise pas. Il ne mesure pas l'incertitude du modèle ni la qualité des données. La couverture historique est affichée séparément.

## Historique limité et pondération adaptative

Le moteur exige toujours au moins 5 matchs récents dans le championnat pour chaque équipe. Le seuil minimal de 3 matchs domicile/extérieur n'est plus bloquant : le poids du contexte spécifique est réduit linéairement en fonction du nombre de matchs disponibles.

Avec les paramètres actuels :
- 0 match dans le contexte : 0 % contexte / 100 % général.
- 1 match : 20 % contexte / 80 % général.
- 2 matchs : 40 % contexte / 60 % général.
- 3 matchs ou plus : 60 % contexte / 40 % général.

La moyenne générale reste obligatoire ; une équipe avec moins de 5 matchs historiques ne reçoit toujours pas de prédiction. Le poids réellement appliqué est affiché dans les diagnostics. Cette politique change le moteur : les anciens calibrateurs ne sont donc pas compatibles. L'application les désactive tant qu'un registre n'a pas été réentraîné avec la politique `adaptive_linear_v1` et validé hors échantillon.

## Limites actuelles

- Pas de récupération automatique des cotes bookmaker.
- Pas d'enregistrement permanent des cotes saisies, des propositions ou de leur règlement dans un historique dédié.
- Pas de preuve de ROI positif : la validation de calibration des marchés de buts ne prouve pas une rentabilité bookmaker.
- Les calibrateurs doivent être ajustés pour le championnat et le marché concernés ; une probabilité brute ne doit jamais être présentée comme calibrée.
- Pas de paris combinés : les dépendances entre événements ne sont pas modélisées.

## Étapes

1. **Qualité du modèle** — évaluer chaque marché par championnat avec Brier, Log Loss, courbes de calibration, effectifs et incertitude.
2. **Backtest** — tester chronologiquement une stratégie de sélection avec des cotes historiques horodatées avant toute conclusion de rentabilité.
3. **Historique** — concevoir un historique dédié des propositions, des cotes horodatées et des résultats réels, isolé de prediction_history.
4. **Combinaisons** — ne les envisager qu'après estimation des probabilités conjointes, et non en multipliant naïvement des probabilités d'événements corrélés.

## Garde-fous

- PostgreSQL local uniquement.
- Aucune modification des données existantes ni des tables matches et prediction_history.
- Aucun appel API-Football sans autorisation explicite.
- Aucune probabilité brute affichée comme calibrée.
- Aucune cote bookmaker inventée et aucune promesse de gain.
- Ne pas afficher artificiellement quatre propositions si certains marchés ne passent pas les contrôles de calibration.

Cette feuille de route ne constitue pas une preuve de rentabilité.
