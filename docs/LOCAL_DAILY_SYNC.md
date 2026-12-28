# Synchronisation quotidienne sur Windows

La base PostgreSQL locale reste la base centrale du projet. La synchronisation quotidienne utilise Open-Matchday pour les calendriers et les scores des cinq championnats suivis : Premier League, Liga, Serie A, Bundesliga et Ligue 1.

## Installation

Depuis la racine du dépôt, dans PowerShell :

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install_daily_sync_task.ps1
~~~

Par défaut, la tâche est planifiée tous les jours à **06:15, heure locale**. Pour choisir une autre heure :

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install_daily_sync_task.ps1 -StartTime "07:00"
~~~

La tâche utilise le compte Windows courant et la base PostgreSQL locale. Le PC doit être allumé et connecté à Internet.

## Première exécution : simulation recommandée

Avant la première écriture, lancer une simulation :

~~~powershell
.\.venv\Scripts\python.exe .\scripts\sync_fixtures.py --dry-run
~~~

Ou via le script PowerShell :

~~~powershell
.\scripts\run_daily_sync.ps1 -DryRun
~~~

La simulation télécharge et valide les dix fichiers CSV, lit les équipes et les matchs PostgreSQL, puis affiche les insertions, mises à jour, conflits et lignes ignorées. Elle ne modifie aucune donnée.

## Synchronisation réelle

Après vérification de la simulation et sauvegarde de PostgreSQL :

~~~powershell
.\.venv\Scripts\python.exe .\scripts\sync_fixtures.py --apply
~~~

Ou :

~~~powershell
.\scripts\run_daily_sync.ps1 -Apply
~~~

La tâche quotidienne Windows utilise également `-Apply` ; réinstaller la tâche après mise à jour du dépôt pour appliquer cette configuration.

La tâche quotidienne Windows appelle le même point d'entrée. Aucun compte, clé API ou quota API-Football n'est nécessaire pour Open-Matchday.

## Règles de protection

- PostgreSQL reste la base principale ; aucun historique n'est supprimé.
- Seuls les cinq championnats configurés et la saison 2026/27 sont synchronisés.
- Les dix CSV sont téléchargés et validés avant toute connexion en écriture.
- Les équipes doivent correspondre sans ambiguïté à la table public.teams.
- Un match existant est rapproché uniquement dans la même compétition, avec les mêmes équipes domicile/extérieur et une date à ±2 jours.
- Les rapprochements ambigus ou avec un écart de date supérieur à deux jours sont ignorés et signalés ; aucune correspondance éloignée n'est devinée.
- Un score final déjà enregistré n'est jamais remplacé par un score différent provenant de la source ; tout conflit est ignoré et signalé.
- Les fichiers de calendrier ne peuvent jamais effacer ou rétrograder un score final.
- Les prédictions existantes restent intactes. Les prédictions automatiques ne sont créées que pour les futurs matchs éligibles, à partir du 21/12/2026 inclus.
- Les matchs datés du jour même sont exclus de la génération automatique, car PostgreSQL ne stocke pas l'heure de coup d'envoi.
- La synchronisation ne règle pas automatiquement les prédictions : la validation des scores reste dans le tableau de performance.

## Journaux et diagnostic

Les journaux sont stockés dans :

~~~text
%LOCALAPPDATA%\FootballPredictionAI\logs
~~~

Pour lancer la tâche manuellement :

~~~powershell
Start-ScheduledTask -TaskName "FootballPredictionAI-DailySync"
~~~

Pour consulter son état :

~~~powershell
Get-ScheduledTaskInfo -TaskName "FootballPredictionAI-DailySync"
~~~

Pour la supprimer :

~~~powershell
Unregister-ScheduledTask -TaskName "FootballPredictionAI-DailySync" -Confirm:$false
~~~

## Audit préalable

Le script suivant reste disponible en lecture seule :

~~~powershell
.\.venv\Scripts\python.exe .\scripts\audit_open_matchday.py
~~~

Il compare la couverture Open-Matchday avec PostgreSQL sans effectuer d'écriture.
