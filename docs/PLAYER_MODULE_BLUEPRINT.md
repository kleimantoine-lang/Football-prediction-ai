# Module « Pronostics joueurs » — plan technique

> Document de préparation uniquement. Aucun changement de l'application ou de la base de données n'est effectué ici. Les décisions dépendant de la qualité réelle des données seront prises après l'audit API-Football.

## 1. Objectif et périmètre

Créer une rubrique Streamlit indépendante du moteur de pronostics de matchs, destinée aux marchés de statistiques individuelles.

Marchés prévus :
- **Buteur** : joueur marque au moins un but.
- **Tirs cadrés** : seuils 1+, 2+, 3+.
- **Tirs totaux** : seuils 2+, 3+, 4+.
- **Passeur décisif** : joueur réalise au moins une passe décisive.

Hors périmètre : cartons. Les cotes ne seront pas récupérées automatiquement : l'utilisateur saisira les cotes Winamax et Betclic.

## 2. Principes non négociables

1. **Isolation** : ne pas modifier le moteur existant, ses marchés, ses tables ni l'historique classique.
2. **Zéro différent d'une donnée inconnue** : 0, null et champ absent sont trois états distincts. Un null ne sera jamais transformé automatiquement en zéro.
3. **Pas de probabilité sans preuve** : couverture, échantillon et qualité des données doivent être visibles. Si les données sont insuffisantes, le marché est désactivé ou marqué « données insuffisantes ».
4. **Pré-match uniquement** : seules les informations disponibles à l'heure de génération du pronostic peuvent servir de variables explicatives.
5. **Évaluation chronologique** : entraînement sur le passé, validation sur une période ultérieure, test final encore plus récent. Aucun mélange aléatoire qui ferait fuiter le futur.
6. **Traçabilité** : conserver la version du modèle, l'heure de calcul, les données disponibles, la probabilité, la cote saisie et le résultat final.
7. **Aucune promesse de gain** : afficher une estimation et son incertitude, jamais une certitude.

## 3. Résultats de l'audit API-Football — saison 2024

Audit terminé le 9 décembre 2026 : 250 matchs (50 par championnat), 10 547 lignes joueur/match, sans erreur API dans le rapport final.

### 3.1 Lecture globale

| Champ | Valeurs renseignées sur toutes les lignes |
|---|---:|
| Minutes | 73,3 % |
| Passes décisives | 73,1 % |
| Passes totales | 72,3 % |
| Tacles | 39,9 % |
| Tirs totaux | 27,5 % |
| Passes clés | 27,5 % |
| Tirs cadrés | 15,8 % |
| Buts | 5,9 % |

Ces pourcentages globaux sont fortement affectés par 2 813 lignes (26,7 %) où les minutes et les huit champs audités sont tous null. Ces lignes correspondent à des joueurs sans minutes renseignées dans le match ; elles ne doivent pas être mélangées aux apparitions effectives dans le jeu d'entraînement.

### 3.2 Couverture parmi les 7 734 lignes avec minutes > 0

| Champ | Valeurs ou zéros explicitement renseignés |
|---|---:|
| Minutes | 100,0 % |
| Passes décisives | 99,6 % |
| Passes totales | 98,5 % |
| Tacles | 54,5 % |
| Tirs totaux | 37,5 % |
| Passes clés | 37,4 % |
| Tirs cadrés | 21,6 % |
| Buts | 8,0 % |

Les passes décisives sont renseignées sous forme de zéro explicite ou de valeur positive dans 7 706 apparitions sur 7 734. C'est le champ le plus prometteur pour une première expérimentation, sous réserve de vérifier les 28 null restants et la cohérence des valeurs positives avec les événements du match.

Les passes totales et les minutes sont également très bien renseignées parmi les joueurs ayant joué. Elles peuvent servir de variables de contexte/qualité d'apparition, pas de marchés prioritaires.

### 3.3 Comparaison par championnat parmi les joueurs avec minutes > 0

| Championnat | Tirs totaux | Tirs cadrés | Buts | Passes décisives |
|---|---:|---:|---:|---:|
| Premier League | 38,8 % | 22,4 % | 8,5 % | 100,0 % |
| Liga | 34,3 % | 17,8 % | 6,1 % | 100,0 % |
| Serie A | 37,7 % | 21,0 % | 7,8 % | 100,0 % |
| Bundesliga | 38,9 % | 24,2 % | 9,4 % | 100,0 % |
| Ligue 1 | 37,8 % | 22,4 % | 8,4 % | 98,2 % |

La Bundesliga ressort légèrement mieux pour les tirs cadrés et les buts renseignés, mais les écarts ne suffisent pas à eux seuls à déclarer un championnat fiable pour un marché.

### 3.4 Interprétation et décisions provisoires

- **Filtrage obligatoire :** séparer les joueurs ayant joué (minutes > 0) des lignes sans minutes. Une ligne sans minutes ne constitue pas une observation négative.
- **Passes décisives :** candidat prioritaire pour un prototype de dataset et un backtest, car le champ est presque complet parmi les apparitions et contient des zéros explicites. Cela ne prouve pas encore que les probabilités seront prédictives ou bien calibrées.
- **Tirs totaux et tirs cadrés :** données encore trop incomplètes pour transformer les null en zéro. Ne pas entraîner ces marchés avant une vérification dédiée.
- **Buts :** seulement 8,0 % de valeurs non nulles parmi les joueurs ayant joué. Il faut déterminer si null signifie « aucun but » ou « donnée non disponible » en comparant les buts joueurs aux événements et aux scores de matchs. Aucun recodage automatique.
- **Tacles :** couverture intermédiaire (54,5 % parmi les apparitions), à laisser de côté pour le périmètre initial.
- **Zéro / null / champ absent :** conserver trois états distincts dans le stockage et le pipeline. Le script d'audit classe la réponse API telle qu'elle est reçue ; il ne détermine pas la signification métier d'un null.

L'audit porte sur un échantillon de 250 matchs de la saison 2024, pas sur l'intégralité des saisons ni sur les saisons actuelles. Les conclusions sont des décisions de faisabilité initiales, pas une validation de modèle.

## 4. Données nécessaires pour une probabilité pré-match

Les statistiques de match sont des observations après le coup de sifflet final. Elles alimentent l'historique et l'entraînement, mais ne suffisent pas à elles seules à prévoir la prochaine rencontre.

Variables candidates, sous réserve de disponibilité avant match :
- historique récent du joueur : minutes, titularisations, tirs, tirs cadrés, buts, passes décisives ;
- taux par 90 minutes et volume moyen par apparition ;
- probabilité de jouer et minutes attendues ;
- rôle/position et statut titulaire ou remplaçant lorsqu'une information pré-match fiable existe ;
- domicile/extérieur ;
- force défensive et tirs concédés par l'adversaire, si ces données sont disponibles ;
- taille de l'échantillon, récence et qualité des données.

Les absences, compositions et titularisations ne doivent pas être inventées. Si aucune source fiable et autorisée ne les fournit, l'interface doit signaler cette limite et réduire la confiance.

## 5. Méthode de modélisation à comparer

Ne pas choisir le modèle avant le backtest. Construire des références simples puis comparer des candidats adaptés au type de marché :
- **Buts / passes décisives** : taux historiques régularisés et modèles de comptage adaptés, avec prise en compte du temps de jeu.
- **Tirs / tirs cadrés** : modèles de comptage ou probabilités de dépassement de seuil, avec minutes attendues et rôle.
- **Titularisation / temps de jeu** : estimation séparée si les données permettent réellement de l'apprendre.

Éviter les taux bruts sur petits échantillons : utiliser une régularisation vers une moyenne de référence et afficher le nombre de matchs/minutes observés. Tester les modèles simples avant les modèles complexes.

Pour un seuil k+, la probabilité affichée est P(statistique >= k). La cote théorique décimale est 1 / probabilité, uniquement si la probabilité est strictement positive.

## 6. Évaluation et calibration

Pipeline recommandé :
1. Construire les observations historiques sans utiliser d'information postérieure au match.
2. Définir les dates de coupure chronologiques.
3. Ajuster sur la période d'entraînement.
4. Choisir les paramètres sur validation uniquement.
5. Mesurer une seule fois les performances sur le test final.
6. Comparer à des références simples (fréquence historique / moyenne de ligue).
7. Calibrer les probabilités uniquement si le volume de données le permet.

Mesures à suivre :
- Brier Score et Log Loss pour la qualité probabiliste ;
- courbes de calibration et écart entre probabilités annoncées et fréquences observées ;
- précision/rappel à titre descriptif, sans les confondre avec la qualité des probabilités ;
- résultats par marché, championnat, saison et tranche de probabilité ;
- nombre d'observations et intervalles d'incertitude.

Un marché qui n'a pas assez d'observations ou qui ne bat pas une référence raisonnable reste expérimental et ne doit pas être présenté comme un « value bet ».

## 7. Comparaison des cotes manuelles

Pour chaque sélection, l'utilisateur saisit séparément la cote Winamax et la cote Betclic (champs facultatifs).

Calculs :
- probabilité implicite brute : 1 / cote ;
- cote juste du modèle : 1 / probabilité modèle ;
- EV théorique par unité misée : probabilité modèle × cote - 1.

Afficher le meilleur prix saisi, l'écart par rapport à la cote juste et l'EV estimée. Ne pas appeler cela une valeur sûre : l'EV dépend directement de la calibration du modèle et de la qualité des données. Les marges du bookmaker ne sont pas retirées automatiquement si le marché complet n'est pas connu.

## 8. Interface envisagée

Nouvelle entrée indépendante dans la navigation : **Pronostics joueurs**.

Écran de sélection :
- championnat, match et joueur ;
- marché et seuil ;
- probabilité estimée et cote juste ;
- cote Winamax saisie et cote Betclic saisie ;
- meilleur prix disponible parmi les deux saisies ;
- EV estimée et niveau de fiabilité des données ;
- explication lisible : temps de jeu observé, forme statistique, taille de l'échantillon et limites.

Écrans complémentaires :
- historique des pronostics joueurs ;
- résultats réglés et bilan par marché ;
- qualité/couverture des données ;
- explication pédagogique des probabilités, cotes et EV.

Le niveau de risque doit être explicable et ne doit pas être un simple code couleur arbitraire. Il peut combiner incertitude statistique, qualité des données, dépendance au temps de jeu et volatilité du marché, une fois ces éléments mesurables.

## 9. Stockage isolé proposé (à valider après audit)

Tables séparées, sans modifier matches ni prediction_history :
- player_match_stats : observations historiques brutes/normalisées, identifiants fournisseur, match, joueur, équipe, minutes et statistiques, statut de chaque champ, source et horodatage d'import ;
- player_predictions : match, joueur, marché, seuil, probabilité, cote juste, version du modèle, horodatage et résumé des données pré-match ;
- player_prediction_odds : cotes saisies, bookmaker, utilisateur/saisie et horodatage ;
- player_prediction_results : résultat observé, statut de règlement et date ;
- éventuellement player_model_runs : version, période d'entraînement, métriques et statut expérimental.

Contraintes à prévoir : clés uniques fournisseur pour rendre les imports idempotents, clés étrangères, index de recherche, timestamps UTC et conservation des valeurs manquantes sans conversion silencieuse.

Aucune migration Supabase ne sera exécutée avant validation de l'audit et accord explicite.

## 10. Plan de réalisation

- [x] Terminer l'audit de 250 matchs (saison 2024, cinq championnats).
- [x] Lire les rapports JSON/CSV et comparer les champs par championnat.
- [ ] Vérifier le sens des null pour buts, tirs et tirs cadrés en les comparant aux événements et scores des matchs.
- [ ] Contrôler les 28 null du champ passes décisives parmi les apparitions.
- [ ] Définir le schéma isolé et le processus d'import après validation sémantique des données.
- [ ] Construire un jeu de données chronologique sans fuite d'information.
- [ ] Backtester les modèles candidats et vérifier leur calibration.
- [ ] Implémenter la rubrique Streamlit indépendante.
- [ ] Ajouter saisie manuelle Winamax/Betclic et suivi des résultats.
- [ ] Ne promouvoir un marché que si les tests le justifient.

## 11. État actuel au 9 décembre 2026

- Audit API-Football saison 2024 terminé : 250/250 matchs, 10 547 lignes joueur/match, cinq championnats.
- Les rapports finaux sont disponibles dans `data/player_data_audit/audit_report.json` et `audit_report.csv`; les lignes détaillées sont dans `player_match_stats.jsonl`.
- Les fichiers de rapport et les données brutes sont actuellement présents sur la branche `main`. Le JSONL représente environ 6,2 Mo. Toute décision de conservation ou de déplacement doit être explicite ; ne pas supprimer les données.
- Le premier axe expérimental recommandé est le marché des passes décisives, après contrôle des 28 null restants et validation des événements. Les marchés tirs et buts restent bloqués tant que le sens des null n'est pas clarifié.
- Prochaine étape : audit ciblé des null par comparaison avec les événements et les scores des matchs, puis construction d'un dataset d'apparitions chronologique. Les joueurs sans minutes (> 0) sont exclus des observations d'apparition ; leurs lignes ne sont pas des résultats négatifs.
- Aucun modèle joueur de production, aucune migration Supabase et aucune modification du moteur classique n'ont été réalisés.
- Le module doit rester indépendant de `matches`, `prediction_history` et du moteur de pronostics existant.


## 12. Audit des identités fournisseur

Le script `scripts/audit_player_identity.py` contrôle les identifiants joueurs déjà importés dans PostgreSQL local.

Exécution :

```powershell
$env:DATABASE_TARGET = "local"
python scripts/audit_player_identity.py
```

Le script force la cible `local`, vérifie que la base connectée est exactement `football_prediction`, puis ouvre une transaction PostgreSQL en lecture seule. Il ne fait aucun appel API et ne modifie aucune table.

Rapports produits dans `reports/player_identity_audit/` :
- `identity_audit.json` : synthèse complète, classifications et observations ;
- `identity_audit_summary.csv` : identifiants à examiner, noms, équipes, compétitions et priorités ;
- `identity_audit_observations.csv` : détail des observations des identifiants signalés.

Classifications :
- `raw_identity_mismatch` : identifiant joueur ou fixture du payload brut différent de la colonne normalisée ;
- `multiple_teams_and_names` : plusieurs équipes et plusieurs noms normalisés pour le même identifiant ;
- `multiple_teams_review` : plusieurs équipes pour le même identifiant ; un transfert peut être légitime, donc ce n'est pas une collision automatiquement confirmée ;
- `raw_player_name_mismatch` : nom du payload brut différent du nom normalisé ;
- `name_variants_review` : plusieurs noms réellement différents pour le même identifiant ;
- `formatting_variants` : différences limitées aux accents, à la ponctuation ou à la casse ;
- `consistent` : aucune anomalie détectée par ces contrôles.

Les niveaux de priorité sont des priorités de revue, pas une décision d'identité. Le script ne fusionne, ne renomme et ne supprime aucun joueur. Les transferts et les changements de nom doivent être vérifiés avant toute correction.

Tests unitaires : `python -m unittest discover -s tests -p "test_player_stats_importer.py" -v`.
