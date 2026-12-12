# Périmètre produit — Pronostics joueurs et Paris Audacieux

## Objectif

Développer deux rubriques autonomes dans l'application, toutes deux alimentées exclusivement par PostgreSQL local. Le moteur historique des pronostics de matchs reste inchangé.

## 1. Pronostics joueurs

### Marchés envisagés
- Buteur (1+ but)
- Tirs cadrés (1+, 2+, 3+)
- Tirs totaux (2+, 3+, 4+)
- Passeur décisif (1+ passe décisive)

Les cotes Winamax et Betclic sont saisies manuellement dans un premier temps. Aucun appel bookmaker automatique n'est prévu.

### Conditions de publication
- Un pronostic n'est affiché que si le modèle dispose de données pré-match et d'une évaluation chronologique suffisantes.
- Les statistiques post-match alimentent l'historique d'entraînement, jamais les variables connues avant le match.
- Les lignes avec minutes NULL ne sont pas assimilées à des apparitions négatives.
- Les valeurs NULL, zéro explicite et champ absent restent distinctes.
- Afficher la taille d'échantillon, la couverture, les minutes observées/attendues lorsqu'elles sont disponibles, la version du modèle et la date de calcul.
- En l'absence de composition, de temps de jeu attendu ou de données adverses fiables, signaler cette limite et réduire le niveau de confiance. Ne jamais inventer une titularisation.

### Ordre de développement dicté par l'audit existant
1. Passeur décisif : candidat prioritaire pour prototype, après vérification des 28 valeurs NULL parmi les apparitions.
2. Tirs totaux et tirs cadrés : bloqués en publication tant que le sens des NULL et la couverture ne sont pas validés.
3. Buteur : bloqué en publication tant que les NULL ne sont pas réconciliés avec les événements et les scores.
4. Cartons : hors périmètre initial.

Un marché non validé peut être visible comme « en préparation », mais ne doit pas produire de probabilité ou de sélection présentée comme fiable.

## 2. Paris Audacieux

### Présentation souhaitée
- Rubrique gratuite.
- Objectif produit : 20 propositions quotidiennes.
- Priorité d'affichage aux cotes élevées, avec tri explicite par cote décroissante.
- Chaque proposition doit afficher l'événement, le marché, la sélection, la cote disponible/saisie, la probabilité estimée si elle est validée, le niveau de risque et une justification courte.
- Les sélections doivent être distinctes, traçables et enregistrées pour pouvoir mesurer leurs résultats réels.
- Afficher clairement les paris très spéculatifs et la possibilité de perte totale de la mise.

### Garde-fous
- Une cote élevée ne suffit jamais à rendre un pari intéressant.
- Ne pas fabriquer 20 sélections pour remplir la page : si moins de 20 sélections satisfont les contrôles de qualité, afficher le nombre réellement disponible et expliquer pourquoi.
- Ne pas calculer d'EV avec une probabilité non validée.
- Séparer risque élevé (variance / probabilité de réussite plus faible) et value théorique (écart entre probabilité estimée et cote), qui sont deux notions différentes.
- Aucun langage de gain garanti, de pari sûr ou de revenu.
- Ne pas proposer de montant de mise personnalisé.
- Les performances sont calculées uniquement à partir des résultats effectivement réglés, avec taille d'échantillon et historique visibles.

### Sources et génération
- Réutiliser les probabilités des modèles de match existants uniquement après vérification de leur disponibilité et de leur calibration.
- Ne pas inventer de cotes bookmaker. En attendant une source autorisée, la cote est saisie ou importée par l'utilisateur.
- Les sélections quotidiennes sont persistées dans des tables dédiées PostgreSQL local, avec instantané de la probabilité, cote, justification, date de calcul et version du modèle.

## 3. Architecture et sécurité

- Deux rubriques indépendantes : « Pronostics joueurs » et « Paris Audacieux ».
- PostgreSQL local est l'unique base.
- Ne pas modifier le moteur existant ni les tables `matches` et `prediction_history`.
- Utiliser des tables dédiées pour les sélections et leur règlement.
- Toute nouvelle migration doit être accompagnée de tests, d'une sauvegarde et d'une procédure de retour arrière.
- Ne jamais faire d'appel API-Football sans autorisation explicite.
- Aucun changement de schéma ni import de données n'est effectué par ce document.

## 4. Étapes de réalisation

1. Auditer les données pré-match disponibles pour les prochains matchs et les identifiants joueurs.
2. Valider sémantiquement les champs NULL du module joueur.
3. Construire les datasets et backtests chronologiques.
4. N'activer que les marchés joueurs qui passent les seuils de qualité et de calibration.
5. Implémenter les pages Streamlit et l'historique dédié.
6. Construire Paris Audacieux avec tri par cotes élevées, garde-fous de qualité et suivi des résultats.
7. Tester l'ensemble contre PostgreSQL local et vérifier que les écrans classiques restent inchangés.

## État initial

Ce document fixe le périmètre de développement. Il ne constitue pas une validation des modèles ni une promesse de disponibilité immédiate de 20 sélections chaque jour.
