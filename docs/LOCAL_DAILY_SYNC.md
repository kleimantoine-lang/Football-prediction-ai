# Synchronisation quotidienne sur Windows

La base PostgreSQL du projet tourne sur le PC local. Un runner GitHub hébergé ne peut donc pas la joindre directement. Cette automatisation utilise le Planificateur de tâches Windows sur la machine qui héberge PostgreSQL. Après chaque synchronisation API-Football, elle génère aussi les prédictions manquantes pour les rencontres futures éligibles.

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
- Le PC doit disposer d'un accès Internet pour appeler API-Football.
- Le compteur quotidien API-Football s'initialise automatiquement au premier appel du jour. Aucune commande manuelle `init_api_quota.py` n'est nécessaire.
- Le suivi du quota quotidien et de la limite glissante par minute reste actif ; les en-têtes renvoyés par API-Football corrigent le compteur local avec la consommation réelle du fournisseur.
- Les prédictions automatiques commencent au 21/12/2026 inclus. Les rencontres datées du jour même sont volontairement ignorées : la base stocke une date sans heure de coup d'envoi, donc le système ne peut pas garantir qu'une prédiction est antérieure au match.
- Une seule prédiction existante par match est conservée ; les matchs déjà analysés manuellement ne sont pas dupliqués.
- Si l'historique statistique d'une équipe ou du championnat est insuffisant, le match est ignoré et signalé dans le journal. Aucune probabilité artificielle n'est créée.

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

- Cette tâche synchronise les calendriers et scores API-Football, puis génère les prédictions automatiques.
- Elle consomme le quota API-Football selon le nombre de saisons et de compétitions synchronisées. Le compteur interne conserve une marge de sécurité et bloque les appels lorsque le budget configuré est atteint.
- Elle ne tourne pas lorsque la session Windows du compte est fermée. Le mode « même si l'utilisateur n'est pas connecté » nécessite une configuration d'identifiants Windows distincte.
- Le script existant scripts/sync_fixtures.py reste la source de vérité pour la logique de synchronisation.


## Audit préalable Open-Matchday (lecture seule)

Avant toute bascule du fournisseur, lancer depuis la racine du dépôt :

~~~powershell
.\\.venv\\Scripts\\python.exe .\\scripts\\audit_open_matchday.py
~~~

Ce script télécharge les CSV 2026/27 des cinq championnats, vérifie les colonnes, rapproche prudemment les noms d'équipes et compare les rencontres à PostgreSQL. Il est strictement en lecture seule : il ne crée ni équipe ni match et ne modifie aucun score. Examiner les équipes non rapprochées et les écarts avant d'implémenter l'import en production.
