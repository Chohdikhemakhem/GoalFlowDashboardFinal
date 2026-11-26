# Réconciliation des identités GP — plan contrôlé

## Diagnostic

Le rapprochement historique utilisait parfois `(nom normalisé, agence)` comme
clé d'identité. Une même personne présente dans plusieurs agences pouvait donc
être traitée comme plusieurs GP. `CONTRACT_NO` reste toutefois la clé métier
des crédits et ne doit pas être remplacée par une clé d'agent.

Le diagnostic de référence est CURRENT_STATE 72 du 19/10/2026, comparé au
snapshot 71 du 17/10/2026 : 180 identités MCR, 194 fiches actives, 13 groupes
confirmés dans le référentiel métier (26 fiches) et aucun transfert appliqué.
Bouthaina.Amroussi correspond aux fiches 240 et 242, avec les comptes 422 et
448 ; son état métier approuvé est INACTIF, agence de référence TCV.

## Règle applicative introduite

`backend/app/services/agent_identity.py` contient désormais un registre
explicite des 13 décisions communiquées. Ce registre ne fusionne pas les noms
inconnus : un homonyme non référencé reste ambigu. Les services de cycle de
vie, d'audit des comptes et de provisionnement :

- rapprochent une identité confirmée indépendamment de l'agence des crédits ;
- retiennent l'agence actuelle approuvée pour choisir la fiche opérationnelle ;
- n'interprètent pas une fiche secondaire comme une nouvelle personne ;
- n'effectuent ni fusion, ni suppression, ni désactivation automatique lorsque
  plusieurs comptes canoniques existent ;
- continuent d'analyser chaque crédit par `CONTRACT_NO`.

## Modèle persistant recommandé avant consolidation

Le modèle durable à appliquer après validation technique et métier est une table
`agent_identities` :

- `canonical_key` unique ;
- nom d'affichage ;
- `current_agency_id` nullable ;
- statut (`ACTIVE`, `INACTIVE`, `PENDING_REVIEW`) ;
- validateur, date, source et journal d'audit.

Ajouter ensuite `agents.canonical_identity_id` nullable, avec une contrainte
garantissant une seule fiche opérationnelle active par identité confirmée.
Les fiches secondaires restent présentes pour les clés étrangères historiques.
Cette évolution de schéma n'est pas exécutée dans le cadre de cette correction.

## Plan d'exécution ultérieur (non exécuté)

1. Exporter les fiches, comptes, matricules, références historiques et
   contraintes FK ; produire un checksum et un plan de retour arrière.
2. Créer les identités canoniques et leurs associations dans une transaction
   séparée, avec audit par décision RH.
3. Choisir le compte conservé uniquement après validation ; révoquer les
   sessions et désactiver les comptes de Bouthaina dans une opération séparée.
4. Vérifier chaque `CONTRACT_NO` dans CURRENT_STATE avant toute correction
   d'affectation ; ne jamais déplacer un historique d'agence implicitement.
5. Recalculer les diagnostics, les métriques et la planification ; comparer les
   références avant/après et conserver les fiches historiques.

Aucune étape de ce plan n'a modifié la base, les comptes, les matricules, les
 crédits, les missions ou les sessions.
