# Gestionnaire qualité des données — version simple

## Objectif
Ajouter une page d'administration PostgreSQL locale pour inspecter les données joueurs et corriger une valeur uniquement après validation explicite.

## Périmètre initial
- Tableau de bord en lecture seule : volumes et valeurs manquantes par statistique.
- Recherche d'une observation joueur par identifiant, joueur, match ou équipe.
- Modification manuelle limitée aux champs numériques connus : minutes, buts, passes décisives, tirs, tirs cadrés, passes clés, passes totales et tacles.
- Une valeur vide reste NULL ; aucune conversion automatique de NULL en zéro.
- Justification obligatoire et journal d'audit avant/après.
- Contrôle optimiste : la correction est refusée si la valeur a changé depuis l'ouverture du formulaire.
- Aucune correction automatique par IA dans cette première version. L'IA pourra ensuite proposer, jamais appliquer silencieusement.

## Sécurité
- La migration est fournie mais n'est pas exécutée automatiquement.
- L'écran reste en lecture seule tant que la table d'audit n'existe pas.
- Transactions PostgreSQL ; verrouillage de la ligne ; whitelist stricte des colonnes.
- Les tables historiques ne sont pas modifiées par la migration.
- Pas de synchronisation API ni d'appel externe.

## Validation
- Tests unitaires des conversions, du rejet de valeurs négatives et de la whitelist.
- CI compile les fichiers et exécute les tests.
- Test local de l'interface et de la transaction après validation de la migration par l'utilisateur.

## Hors périmètre pour cette première version
- Correction automatique IA.
- Fusion d'identités joueurs.
- Modification des scores et des équipes.
- Réécriture ou nettoyage massif des données historiques.
