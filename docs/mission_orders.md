# Ordres de mission

Le module est intégré au Planning DAO via `POST /api/v1/planning/actions`.

## Déclenchement et localisation

Les codes `VISITE_EFFECTUEE` et `DEPLACEMENT` déclenchent une ligne OM. Le formulaire demande un gouvernorat, une délégation dépendante et un téléphone client de huit chiffres. Le backend vérifie l’association entre les deux codes et construit l’adresse officielle sous la forme `DÉLÉGATION, GOUVERNORAT`. Les autres types d’action ne créent aucune ligne OM.

Les prospections du sous-module dédié (`POST /api/v1/planning/prospections`) sont également des actions de déplacement de l’ordre de mission. Elles utilisent le même tableau et le même modèle Word : l’adresse client reprend l’adresse du déplacement, la délégation et le gouvernorat du formulaire, et le motif visite est exactement `Prospection`. Aucun contrat, téléphone client ni client MCR n’est requis. La modification d’une prospection met à jour sa ligne existante et invalide le document brouillon afin que son prochain téléchargement soit régénéré.

Le référentiel persistant est `backend/app/data/tunisia_geo_reference.json`. Il provient de `delegation.pdf` (25 gouvernorats et 263 délégations) et est chargé de manière idempotente au démarrage. Le PDF et les fichiers Excel/Word originaux restent inchangés.

## Regroupement

Le modèle officiel ne définit pas de période métier. Le choix documenté est cumulatif : un seul ordre `DRAFT` par GP et agence, quelle que soit la semaine de planning. Un ordre validé reste figé ; une action ultérieure est placée dans un nouveau brouillon.

## Matricules

`agent-mat.xlsx` est lu lors du rapprochement administrateur (`POST /api/v1/mission-orders/matricules/reconcile` ou `python scripts/reconcile_mission_order_matricules.py`). Les correspondances sont persistées dans `agent_matricules`; les consultations ne relisent pas le fichier. Une matricule absente ou ambiguë conserve la ligne mais bloque la génération finale.

## Document et sécurité

`MISSION_ORDER_TEMPLATE_PATH` pointe vers le modèle officiel `Ordre de mission V4.docx`. Les documents générés sont stockés via `MISSION_ORDER_STORAGE_DIR`, avec une version et une empreinte du modèle. Le fichier original n’est jamais écrasé. Les marqueurs répartis dans les paragraphes et cellules sont remplacés sans reconstruire le document ; les lignes au-delà de 25 sont clonées avec le style du modèle.

Les listes et téléchargements appliquent les périmètres backend existants : le GP voit ses ordres, le chef d’agence ceux de son agence, et les autres rôles conservent leurs permissions.

## Migration

Le projet n’a pas de répertoire Alembic : `Base.metadata.create_all` est suivi de migrations idempotentes dans `backend/app/db/migrations.py`. Les tables de référence et OM sont créées sans suppression ; les colonnes de localisation et de téléphone sont ajoutées de manière non destructive.
