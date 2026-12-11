# Gestion du quota API-Football

## Objectif

Tous les scripts API-Football locaux doivent partager un seul compteur PostgreSQL. Le quota journalier du forfait gratuit est réinitialisé à 00:00 UTC. Le projet utilise un budget interne de **90 requêtes par jour UTC** et **8 requêtes par fenêtre glissante de 60 secondes**. L'offre gratuite permet 100 requêtes par jour et 10 par minute : deux appels restent donc en réserve sur chaque limite. Les en-têtes de réponse du fournisseur sont aussi utilisés pour rapprocher le compteur local de la consommation réelle.

Le compteur est centralisé dans PostgreSQL local. Les scripts refusent d'appeler API-Football si la cible active n'est pas `local`, si la table n'existe pas ou si le compteur du jour n'a pas été initialisé.

## Installation unique

Depuis la racine du projet, avec PostgreSQL local démarré :

```powershell
psql -h localhost -U postgres -d football_prediction -f scripts/migrations/001_api_request_usage.sql
```

On peut aussi ouvrir le fichier SQL dans pgAdmin et l'exécuter sur la base `football_prediction`.

Cette migration crée uniquement la table de suivi des appels. Elle ne modifie ni `matches`, ni `teams`, ni `prediction_history`.

## Initialiser le compteur du jour

Avant le premier appel suivi, consulte le tableau de bord API-Football et relève le nombre de requêtes déjà consommées avec cette clé pendant la journée UTC en cours.

```powershell
python scripts/init_api_quota.py --used-today 12
```

Remplace `12` par le nombre réel. Si tu ne peux pas connaître le nombre déjà consommé aujourd'hui, attends le prochain changement de journée UTC puis initialise avec `--used-today 0`.

L'initialisation est volontairement manuelle et ne remplace jamais un compteur déjà présent. Elle ne peut donc pas remettre le compteur à zéro par accident.

## Vérifier le compteur

```powershell
python scripts/show_api_quota.py
```

## Scripts couverts

- `scripts/audit_player_data.py`
- `scripts/audit_player_events.py`
- `scripts/test_api_football.py`
- Tout futur client/synchroniseur doit impérativement utiliser `src.api.football.api_get()`.

Chaque requête est réservée atomiquement avant l'appel HTTP. Une requête en erreur réseau ou HTTP reste comptée, car elle a tout de même pu atteindre le fournisseur. Les deux limites (journalière et par minute) sont appliquées en base, y compris si plusieurs scripts tournent en parallèle.

Les plafonds par exécution des scripts d'audit restent actifs en plus du plafond journalier partagé. Ainsi, plusieurs scripts ne peuvent plus chacun consommer leur propre quota indépendant.

## Règles d'exploitation

- Ne lance pas les scripts API-Football sur Supabase : le compteur commun est volontairement celui du PostgreSQL local.
- Ne fais pas de requêtes API-Football directement avec `urllib` ou un autre client en dehors de `src.api.football.api_get()`.
- Le workflow GitHub Actions actuel ne doit pas appeler API-Football. La future synchronisation API-Football devra être planifiée sur la machine locale (par exemple avec le Planificateur de tâches Windows) pour utiliser ce même compteur.
- Ne partage jamais la clé `API_FOOTBALL_KEY` et ne la commite jamais.
