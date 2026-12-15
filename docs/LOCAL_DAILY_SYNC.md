# Synchronisation quotidienne sur Windows

La base PostgreSQL du projet tourne sur le PC local. Un runner GitHub hébergé ne peut donc pas la joindre directement. Cette automatisation utilise le Planificateur de tâches Windows sur la machine qui héberge PostgreSQL.

## Installation

Depuis la racine du dépôt, dans PowerShell :

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install_daily_sync_task.ps1
~~~

Par défaut, la synchronisation est planifiée tous les jours à **06:15, heure locale**. Pour choisir une autre heure :

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install_daily_sync_task.ps1 -StartTime "07:00"
~~~

La tâche est enregistrée pour le compte Windows courant, avec un niveau de privilège standard. Elle s'exécute lorsque la session Windows de ce compte est ouverte. Si une tâche portant déjà le même nom existe, l'installation la remplace avec sa nouvelle configuration. Si le PC est éteint à l'heure prévue, le Planificateur la lancera au prochain démarrage grâce à l'option « démarrer dès que possible après un démarrage planifié manqué ».

## Pré-requis

- PostgreSQL local doit être démarré.
- Le fichier privé .streamlit/secrets.toml doit être configuré comme pour un lancement manuel.
- L'environnement .venv est utilisé s'il existe ; sinon le script utilise python.exe du PATH.
- Le PC doit disposer d'un accès Internet pour télécharger les fichiers OpenFootball.

## Journaux et diagnostic

Les journaux sont stockés hors du dépôt, dans :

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

## Limites

- Cette tâche synchronise les calendriers et scores OpenFootball uniquement.
- Elle n'utilise pas API-Football et ne consomme donc pas le quota de cette API.
- Elle ne tourne pas lorsque la session Windows du compte est fermée. Le mode « même si l'utilisateur n'est pas connecté » nécessite une configuration d'identifiants Windows distincte.
- Le script existant scripts/sync_fixtures.py reste la source de vérité pour la logique de synchronisation.
