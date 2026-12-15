# Investigation manuelle des statistiques NULL

## Décision de méthode

Cette phase utilise uniquement les informations déjà enregistrées dans le projet et dans PostgreSQL local.
Aucune deuxième API, aucun nouveau fournisseur et aucun appel API-Football ne sont utilisés.

- Une valeur numérique documentée dans les données internes peut justifier une correction après contrôle de l'identité joueur/match.
- Un zéro n'est retenu que lorsqu'une preuve positive permet de conclure que la valeur est réellement nulle.
- Une absence d'événement, une absence de ligne ou un champ source NULL ne prouve pas un zéro.
- Si les éléments internes ne permettent pas de trancher, la valeur reste NULL.
- Aucune correction en masse n'est permise.

## Script livré

\`python scripts/audit_player_null_evidence.py\`

Le script :
- force la cible PostgreSQL locale ;
- démarre une transaction PostgreSQL READ ONLY ;
- inspecte \`player_match_stats\` si la table est présente ;
- compare chaque statistique à \`raw_values\` et \`field_status\` ;
- distingue les incohérences de métadonnées des valeurs cohérentes ;
- classe les NULL par minutes et poste ;
- inspecte la présence d'éventuelles tables d'événements déjà installées ;
- exporte un résumé JSON et un échantillon de lignes dans \`reports/player_null_evidence/\`.

Il ne met rien à jour, ne migre aucun schéma, ne contacte aucun service externe et ne consomme aucun quota.

## Lecture du résultat

Les catégories \`null_unresolved\`, \`missing_unresolved\` et \`null_without_status\` restent à investiguer. Les catégories \`metadata_conflict_*\` demandent une vérification prioritaire : elles signalent une contradiction entre la colonne PostgreSQL et les métadonnées d'origine.

Les lignes classées \`zero_consistent\` sont déjà des zéros enregistrés de manière cohérente ; le script ne les modifie pas.

## Étape suivante après l'audit

Examiner les observations de façon ciblée, une par une ou par lots homogènes avec preuves identifiables :
1. vérifier que le match interne correspond au bon match source ;
2. vérifier l'identité du joueur et son équipe ce jour-là ;
3. vérifier les minutes et la présence réelle ;
4. examiner les données brutes déjà conservées et les événements existants ;
5. noter la preuve précise ;
6. proposer une correction explicite à valider avant écriture.

Les corrections manuelles doivent conserver la cohérence entre la colonne statistique, \`raw_values\`, \`field_status\` et le journal d'audit.
