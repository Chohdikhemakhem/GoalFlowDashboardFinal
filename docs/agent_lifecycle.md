# Cycle de vie des agents et CURRENT_STATE

Le `CURRENT_STATE` le plus recent est la reference du portefeuille courant,
mais son absence ne constitue jamais a elle seule une preuve de depart.

- **Agent actif** : fiche `agents.is_active = true`, disponible dans les
  listes de travail et rapprochee avec le dernier CURRENT_STATE.
- **Agent sorti / retire** : fiche historique conservee avec
  `is_active = false`, date, batch CURRENT_STATE et administrateur ayant
  confirme le retrait. Ses comptes GP sont desactives et leurs sessions sont
  revoquees.
- **Agent historique** : identite conservee pour les metriques, objectifs,
  ordres de mission et autres faits passes. Elle n'est pas proposee dans les
  listes des agents actifs et n'est jamais supprimee par la synchronisation.
- **Compte utilisateur** : un compte GP est distinct de la fiche agent. Les
  comptes administratifs et les comptes non-GP ne sont jamais candidates par
  ce flux.
- **Presence MCR** : observation d'un nom et d'une agence dans le dernier
  import valide `CURRENT_STATE`; ce n'est pas une identite RH ou un matricule.

`GET /users/agent-lifecycle-sync/preview` est strictement en lecture seule.
Il bloque le retrait lorsque le CURRENT_STATE est absent, vide ou couvre moins
de 65 % des fiches actives. Les doublons de nom, les changements d'agence et
les rapprochements incertains restent ambigus. Ces absences ambiguës sont
affichées séparément avec leur motif et leurs références historiques ; elles
ne sont pas masquées dans la liste des candidats.

Le retrait demande une selection explicite, le batch analyse et la phrase
`RETIRER LES AGENTS`. Il ne supprime aucun credit ni aucune metrique et laisse
une trace dans `agent_lifecycle_sync_audits`.

Un import ou le demarrage ne cree jamais de compte GP absent. Ils rapprochent
uniquement les comptes existants; le provisionnement des nouveaux GP reste une
action explicite dans le module Utilisateurs.

## Contrôle des affectations de crédits

Le contrôle en lecture seule utilise `CONTRACT_NO` comme clé métier entre deux
snapshots `LoanRaw`. Le snapshot courant par défaut est le dernier
`CURRENT_STATE`; la référence par défaut est le dernier `SNAPSHOT` ou
`HISTORICAL_MONTH` antérieur, valide et sans doublon de contrat. L'affectation
applicative est l'enregistrement `PlanningItem` du même `snapshot_date`.

Les endpoints `GET /credit-reconciliation/batches`,
`GET /credit-reconciliation/preview` et
`GET /credit-reconciliation/export.xlsx` sont strictement non mutateurs et
réservés aux rôles Super Admin et Support. Les catégories distinguent les
changements de GP, d'agence, les nouveaux/absents, les affectations
applicatives obsolètes, les identités ambiguës et les doublons de contrat.
Une correction n'est pas appliquée par ce contrôle.
