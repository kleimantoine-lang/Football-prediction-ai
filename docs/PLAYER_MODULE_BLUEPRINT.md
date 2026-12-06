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

## 3. Données à auditer avant de construire le modèle

L'audit saison 2024 porte sur 50 matchs par championnat (250 au total) et distingue pour chaque champ :
- value : valeur renseignée et non nulle ;
- zero : zéro explicite ;
- null : champ présent avec valeur nulle ;
- missing : champ ou chemin absent.

Champs examinés : minutes, tirs totaux, tirs cadrés, buts, passes décisives, passes clés, passes totales et tacles.

Le rapport final devra être lu par championnat et par statistique. La présence d'une couverture annoncée par le fournisseur ne garantit pas que chaque match ou chaque champ soit renseigné.

**Décision reportée après audit :** sélectionner les compétitions et marchés réellement exploitables. Aucun seuil arbitraire de complétude n'est fixé avant de voir les résultats.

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

- [ ] Terminer l'audit de 250 matchs.
- [ ] Lire le rapport JSON/CSV et décider des compétitions/statistiques utilisables.
- [ ] Vérifier les cas null à partir des données brutes et des événements lorsque possible.
- [ ] Définir le schéma isolé et le processus d'import.
- [ ] Construire un jeu de données chronologique sans fuite d'information.
- [ ] Backtester les modèles candidats et vérifier leur calibration.
- [ ] Implémenter la rubrique Streamlit indépendante.
- [ ] Ajouter saisie manuelle Winamax/Betclic et suivi des résultats.
- [ ] Ne promouvoir un marché que si les tests le justifient.

## 11. État actuel

- L'audit API-Football est en cours sur la saison 2024.
- Le premier lancement a traité 55 matchs, puis le deuxième a progressé jusqu'à 82 matchs avec les données précédemment sauvegardées avant l'épuisement du quota quotidien.
- Les fichiers de résultats restent locaux : ils ne doivent pas être commités dans Git.
- Le script d'audit est scripts/audit_player_data.py.
- Aucun code de production du module joueurs ni aucune table Supabase n'a encore été créé.