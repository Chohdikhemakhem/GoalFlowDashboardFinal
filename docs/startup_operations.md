# Démarrage et opérations contrôlées

Le démarrage normal de l’API ne lance ni seed, ni migration, ni création de
schéma, ni normalisation de comptes GP, ni mise à jour Planning. Il vérifie
uniquement, en lecture seule, que le schéma existant est compatible.

Avant toute opération d’écriture, utiliser une base QA isolée ou une copie
restaurable et conserver un rapport de sauvegarde.

## Contrôle de schéma

`python backend/scripts/migrate_schema.py --check` inspecte le schéma sans
écriture. Si le contrôle échoue, ne pas démarrer l’API sur cette base.

Une migration existante ne peut être lancée qu’explicitement avec :

`python backend/scripts/migrate_schema.py --apply --confirm --allow-destructive`

Cette commande peut emprunter des chemins historiques contenant du DDL
destructif. Elle requiert une validation métier et une sauvegarde vérifiée.

## Référentiels runtime

`python backend/scripts/initialize_runtime.py --apply --confirm` ajoute
uniquement les références ou paramètres par défaut absents. Les paramètres
existants ne sont pas écrasés.

## Maintenance GP et Planning

`python backend/scripts/maintenance_runtime_state.py --report` produit le
rapport préalable. Les écritures nécessitent `--confirm`, avec l’option ciblée
`--apply-gp-normalization` ou `--apply-stale-planning-runs`.

## Seed et scheduler

`seed.py` est réservé à la démonstration ou QA et ne fait partie d’aucune
commande de démarrage. Le scheduler Planning est un worker explicitement
opéré, jamais une conséquence du démarrage de FastAPI :

`python backend/scripts/run_planning_scheduler.py`
