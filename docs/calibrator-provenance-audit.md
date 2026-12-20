# Audit de provenance des calibrateurs

## Objectif
Vérifier localement l'intégrité et la traçabilité des deux registres :
- models/calibrators/registry.joblib (actif) ;
- models/calibrators_candidate/registry.joblib (candidat).

L'audit est en lecture seule sur les modèles : aucune connexion PostgreSQL, aucun appel API et aucun entraînement.

## Exécution
Depuis la racine du dépôt, dans l'environnement virtuel :

    python scripts/audit_calibrator_provenance.py

Export JSON facultatif :

    python scripts/audit_calibrator_provenance.py --json-out reports/calibrator_provenance_audit.json

Les chemins peuvent être personnalisés avec --active-dir et --candidate-dir.

## Vérifications
- existence, taille, date de modification et SHA-256 des registres ;
- structure, nombre de calibrateurs, état entraîné et effectifs ;
- présence du manifeste provenance.json ;
- correspondance du SHA-256 et des effectifs entre manifeste et artefact ;
- empreinte des sources enregistrées, lorsque disponibles ;
- différences entre registres : clés, effectifs, seuils et coefficients.

## Limite des anciens registres
Les anciens fichiers registry.joblib ne contiennent ni date ni période d'entraînement. Sans provenance.json, le résultat est UNKNOWN_LEGACY_ARTIFACT. Il ne faut pas déduire la période réelle à partir de la configuration actuelle du script.

## Entraînements futurs
scripts/train_calibrators.py écrit désormais provenance.json après la sauvegarde du registre. Le manifeste enregistre la période et ses bornes, les paramètres du moteur, les marchés, les effectifs, le commit Git, la version Python, les empreintes des scripts sources et le SHA-256 de l'artefact.

Cette modification n'entraîne rien automatiquement : le manifeste sera créé uniquement lors d'un futur lancement manuel de train_calibrators.py.
