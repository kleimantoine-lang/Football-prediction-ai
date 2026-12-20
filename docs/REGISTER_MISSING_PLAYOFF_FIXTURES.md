# Enregistrement manuel des deux barrages 2024/25

## Objectif

Enregistrer dans PostgreSQL local les deux rencontres absentes de public.matches qui empêchent le rattachement des 80 observations du fichier historique player_match_stats.jsonl.

Le script n'appelle aucune API et n'importe aucune statistique joueur. Il crée uniquement deux lignes dans public.matches.

## Rencontres validées

| Fixture API-Football (référence source) | Date | Compétition stockée | Rencontre | Score final | Observations source |
|---|---|---|---|---:|---:|
| 1375858 | 21/05/2025 | Ligue 1 | Metz – Reims | 1–1 | 40 |
| 1375863 | 26/05/2025 | Bundesliga | SV Elversberg – 1. FC Heidenheim | 1–2 | 40 |

Scores vérifiés sur les comptes-rendus des organisateurs :
- Ligue 1 : https://ligue1.com/en/articles/l1_article_2603-relegation-playoff-metz-reims-finish-one-all-heading-into-return-leg
- Bundesliga : https://www.bundesliga.com/en/bundesliga/matchday/2024-2025/relegation/sv-elversberg-vs-1-fc-heidenheim-1846/liveticker

## Sécurité et fonctionnement

- Sans option, le script démarre une transaction READ ONLY, vérifie la base football_prediction, les quatre équipes, l'absence de match existant à la date concernée, l'absence de statistiques déjà enregistrées pour les identifiants fournisseur et le nombre exact de 40 observations par fixture.
- Il refuse toute ambiguïté d'équipe, métadonnée source incohérente, doublon fixture/joueur ou différence de volume.
- Il ne crée jamais les équipes : elles doivent déjà exister exactement une fois dans public.teams.
- Il ne modifie ni teams, ni prediction_history, ni player_match_stats.
- Il n'ajoute pas les identifiants fournisseur dans matches : le schéma actuel ne possède pas cette colonne. Les identifiants API restent dans player_match_stats.provider_fixture_id.
- Il ne met jamais à jour un match existant et refuse toute rencontre déjà présente, même sous une autre compétition ou avec l'ordre domicile/extérieur inversé.
- L'écriture exige --apply, une sauvegarde locale existante et non vide, ainsi que la chaîne de confirmation exacte.
- Le contrôle des volumes après insertion impose exactement deux nouvelles lignes dans matches; toute autre différence déclenche un rollback.

## Étape 1 — simulation (aucune écriture)

Depuis la racine du dépôt, sur la machine qui héberge PostgreSQL local :

    python scripts/register_missing_player_fixtures.py

Vérifier que les deux rencontres sont détectées et que le serveur/base affichés sont bien ceux attendus.

## Étape 2 — sauvegarde

Créer une sauvegarde PostgreSQL fraîche, puis vérifier qu'elle est restaurable avant toute écriture. Exemple de commande pg_dump (adapter le chemin de sortie et les paramètres de connexion locaux) :

    pg_dump -h localhost -p 5432 -U <utilisateur> -d football_prediction -F c -f .\backups\football_prediction_before_playoffs.dump

Le script vérifie seulement l'existence et la taille du fichier fourni; la responsabilité de vérifier la validité/restaurabilité de la sauvegarde reste à l'opérateur.

## Étape 3 — écriture explicite

Uniquement après examen réussi de la simulation et vérification de la sauvegarde :

    python scripts/register_missing_player_fixtures.py --apply --backup .\backups\football_prediction_before_playoffs.dump --confirm REGISTER-VERIFIED-PLAYOFFS

Le script crée les deux rencontres et affiche leurs identifiants internes PostgreSQL. Il ne charge toujours aucune statistique joueur.

## Étape 4 — simuler l'import des observations joueurs

Après validation de l'enregistrement des deux rencontres :

    python scripts/import_player_match_stats.py

Le résultat attendu est que les 250 fixtures historiques soient mappées, sans fixture manquante, et que les 80 observations des deux barrages soient proposées comme nouvelles si elles sont toujours absentes.

Ne pas lancer scripts/import_player_match_stats.py --apply avant d'avoir examiné sa simulation, ses conflits éventuels et sa sauvegarde requise.
