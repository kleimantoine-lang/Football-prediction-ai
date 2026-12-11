# Import des statistiques joueurs vers PostgreSQL local

Ce script importe les observations historiques API-Football dans public.player_match_stats. Il n'appelle aucune API externe.

## Sécurité par défaut

- Sans --apply, le script est en simulation et ouvre une transaction PostgreSQL en lecture seule.
- Il force DATABASE_TARGET=local et vérifie que la base connectée est football_prediction.
- Il ne modifie jamais matches, teams ou prediction_history.
- Il refuse toute fixture non mappée ou ambiguë tant qu'elle n'a pas été explicitement exclue.
- Il conserve les lignes dont les minutes sont NULL et conserve séparément null, zero et missing.
- Une observation déjà présente est ignorée uniquement si son contenu est identique. Un conflit de contenu arrête l'opération.
- Une écriture exige --apply et un chemin de sauvegarde non vide fourni avec --backup.

## Première simulation

Depuis la racine du dépôt, après avoir activé le venv :

```powershell
$env:DATABASE_TARGET = "local"
python scripts/import_player_match_stats.py --exclude-fixture 1375863 --exclude-fixture 1375858
```

Les deux exclusions correspondent aux fixtures signalées comme non retrouvées par audit_all_match_mappings.py. Cette commande ne les exclut que pour la simulation ; elle ne constitue pas une décision d'import définitive.

Vérifier le nombre exact d'observations écartées et le nombre d'observations prévues avant toute écriture.

## Avant un import réel

1. Confirmer que les deux fixtures non retrouvées doivent bien rester hors de cet import.
2. Créer une nouvelle sauvegarde de la base locale après la migration du module joueurs.
3. Vérifier l'archive de sauvegarde avec pg_restore --list <fichier.dump>.
4. Lancer l'import seulement après validation du bilan de simulation.

Exemple de commande d'import, à ne lancer qu'après ces vérifications :

```powershell
python scripts/import_player_match_stats.py --exclude-fixture 1375863 --exclude-fixture 1375858 --apply --backup "C:\chemin\vers\football_local_before_player_import.dump"
```

L'import est transactionnel : toute erreur de validation ou de vérification provoque un rollback.
