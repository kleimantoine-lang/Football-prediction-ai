# Audit de calibration hors échantillon

Le script \`scripts/analyze_calibration_validation.py\` complète la validation
chronologique de la saison 2025-26.

## Exécution

Depuis la racine du dépôt, dans l'environnement virtuel configuré avec
PostgreSQL local et les secrets du projet :

\`\`\`powershell
python scripts/analyze_calibration_validation.py
\`\`\`

Pour changer le dossier de rapports :

\`\`\`powershell
python scripts/analyze_calibration_validation.py --output-dir reports/calibration_validation
\`\`\`

Le script charge uniquement \`models/calibrators/registry.joblib\`. Il ne charge
pas le registre candidat, n'entraîne aucun modèle et n'écrit jamais dans les
registres.

## Méthode

- Période évaluée : du 01/07/2025 inclus au 01/07/2026 exclu.
- Les paramètres du moteur sont alignés sur l'entraînement : 20 matchs récents,
  pondérations 60 % domicile/extérieur et 40 % générale.
- Chaque prédiction historique utilise \`as_of_date=match_date\`. Le moteur
  sélectionne les matchs historiques strictement antérieurs à la rencontre.
- Le Poisson brut et le registre actif sont évalués sur exactement les mêmes
  rencontres et résultats.
- Le bootstrap est apparié au niveau du match : les quatre marchés d'une
  rencontre restent associés pendant chaque rééchantillonnage.
- Le gain est défini comme perte brute moins perte active. Un gain positif
  signifie que le calibrateur actif obtient une perte plus faible.
- Les courbes de fiabilité utilisent dix intervalles de probabilité de même
  largeur. ECE est l'écart absolu moyen pondéré par le nombre d'observations ;
  MCE est le plus grand écart observé dans une classe non vide.

## Fichiers générés

Dans le dossier de sortie :

- \`calibration_audit_*.json\` : synthèse complète, bootstrap, métriques,
  courbes, couverture et détail des matchs ignorés.
- \`calibration_reliability_*.csv\` : données des courbes de fiabilité.
- \`calibration_skipped_*.csv\` : une ligne par rencontre non évaluée.

Les fichiers sont des rapports locaux. Aucun résultat n'est réinjecté dans
PostgreSQL ou dans les modèles.

## Interprétation et limites

- Pour le Brier et le Log Loss, plus bas est meilleur.
- Un intervalle bootstrap à 95 % entièrement positif pour le gain Brier indique
  que l'amélioration est robuste dans ce rééchantillonnage. Un intervalle qui
  recouvre zéro ne permet pas de conclure à un gain net.
- Le taux de réplications positives n'est pas une probabilité que le modèle
  soit meilleur.
- Les intervalles par marché et compétition sont exploratoires ; ils ne sont
  pas corrigés pour les comparaisons multiples. L'agrégat tous championnats
  est le contrôle principal.
- ECE/MCE dépendent du nombre et de la largeur des classes. Toujours examiner
  les effectifs par classe, pas seulement la valeur ECE.
- Une meilleure qualité probabiliste ne prouve ni rentabilité, ni avantage
  contre les cotes bookmaker. Un backtest de paris séparé, avec cotes réellement
  disponibles avant match, marge bookmaker et règles de mise prédéfinies,
  reste nécessaire.
- Les rencontres ignorées sont détaillées avec leur cause. Les erreurs SQL ou
  autres exceptions inattendues ne sont pas absorbées : le script s'arrête
  plutôt que de masquer une défaillance.

## Garde-fous

- PostgreSQL : transaction explicitement \`READ ONLY\`.
- API-Football : aucun appel.
- Modèles : aucun entraînement, sauvegarde ou remplacement.
- Application : aucune modification des prédictions ou de l'affichage.
