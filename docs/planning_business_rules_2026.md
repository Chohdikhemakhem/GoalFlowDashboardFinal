# Planning — règles métier validées

## Priorisation

Le moteur est déterministe : il produit les candidats P1, P2 ou P3 associés
aux règles applicables, puis conserve la priorité la plus forte. Les anciennes
tranches automatiques `DPD >= 91`, `DPD >= 31` et `DPD 8–30`, ainsi que le
score pondéré, ne décident plus de la priorité.

- Taux de remboursement courant : `GLP / montant décaissé * 100`. P1 est
  déclenchée si le taux est inférieur ou égal au maximum P1 ; P2 si le taux
  est strictement supérieur au maximum P1 et inférieur ou égal au maximum P2.
  La variation entre snapshots reste disponible pour le diagnostic, mais ne
  détermine plus la priorité.
- DPD : il reste disponible comme donnée de contexte, pour le risque PAR30 et
  pour la sortie opérationnelle à 120 jours. Il ne crée pas à lui seul une
  priorité P1/P2/P3. Les bornes historiques 15/60 restent stockées pour la
  compatibilité des configurations existantes, mais ne pilotent pas seules le
  moteur opérationnel.
- Risque PAR30 : `30 - DPD` tant que le crédit n'a pas atteint 30 jours.
- Montant restant Schedule d'une échéance :
  `(capital dû + intérêt dû) - (capital payé + intérêt payé)`.
  Seules les valeurs strictement positives sont éligibles : P1 jusqu'à 500 DT,
  P2 au-delà de 500 DT et jusqu'à 1 000 DT. Une valeur nulle, négative ou
  absente ne déclenche aucune priorité Schedule.
- Échéance à J : P1 et signal `SCHEDULE_DUE_TODAY` ; de J-7 à J-1 : candidat
  P3.
- `TOTAL_DUE_AMT` inférieur ou égal au seuil configuré : candidat P2, sans P1.
- À partir de 120 DPD, le dossier est exclu des vues opérationnelles et du
  calendrier sans suppression du crédit, des actions ni de l'historique.

Valeurs initiales versionnées, toutes modifiables par le `SUPER_ADMIN` dans
« Règles métier » :

| Paramètre | Valeur initiale | Unité |
| --- | ---: | --- |
| Taux courant maximum P1 | À valider | % |
| Taux courant maximum P2 | À valider | % |
| DPD maximal P1 (compatibilité, non appliqué seul) | 15 | jours |
| DPD maximal P2 (compatibilité, non appliqué seul) | 60 | jours |
| Risque PAR30 P1 | 3 | jours restants |
| Risque PAR30 P2 | 7 | jours restants |
| Reste Schedule maximum P1 | 500 | DT |
| Reste Schedule maximum P2 | 1 000 | DT |
| Seuil maximum `TOTAL_DUE_AMT` pour P2 | 200 | DT |
| Anticipation J-n | 7 | jours |
| Sortie opérationnelle | 120 | DPD |

La configuration est validée côté serveur : les deux seuils du taux doivent
être définis ensemble et respecter `0 <= P1 < P2 <= 100`; les maxima Schedule
doivent respecter `0 < P1 < P2`. Les anciennes valeurs 10/5, conservées dans
les versions historiques comme seuils de baisse, ne sont jamais réutilisées
comme maxima du taux courant. Tant que les nouveaux seuils de taux ne sont pas
validés explicitement, cette règle reste désactivée. La sortie opérationnelle
ne peut pas être inférieure à 120 DPD.

Proposition soumise à validation métier, non appliquée par défaut : maximum
P1 à 20 % et maximum P2 à 30 %. Les scénarios automatisés utilisent ces deux
valeurs uniquement comme jeu de test explicite.

## Import Schedule

Le pipeline Schedule existant est conservé, y compris son nom de table
historique `restructured_schedule_rows`, mais il accepte désormais toutes les
familles de crédit. Le rapprochement reste fondé sur le numéro de contrat
Abacus normalisé vers `CONTRACT_NO`.

Sur PostgreSQL, le traitement utilise un CSV de transit, `COPY` vers une table
temporaire, une déduplication par `(account_number, installment_no)`, puis un
upsert ensembliste. Il n'effectue aucune suppression globale. Une ligne cible
modifiée est copiée avant mise à jour dans
`restructured_schedule_row_history`; une échéance absente du nouveau fichier
reste conservée. Les compteurs distinguent source, accepté, ignoré, inséré,
modifié et inchangé.

## Planning et missions

- « Planning du mois » est présenté comme « Vue Global ».
- La vue mensuelle propose les périodes calendaires 1–15 et 16–dernier jour ;
  le filtre utilise la date d'échéance Schedule, avec la date du snapshot comme
  repli lorsqu'aucune échéance n'est connue.
- Prospection et évaluation partagent le même sous-module. Les nouvelles
  actions sont `CONTACTER` ou `VISITER`; les anciennes valeurs restent
  consultables.
- Une mission conserve séparément le motif (type d'action) et le type de visite
  (`PROSPECTION` ou `EVALUATION`), dans l'interface et le document Word.
- Chaque ligne de mission possède sa validation `PENDING`, `APPROVED` ou
  `REJECTED`. Le téléchargement est refusé côté serveur tant qu'une ligne
  active n'est pas approuvée.
- Toute modification significative réinitialise l'approbation et produit des
  événements d'audit append-only, comme les décisions de validation.

Les visites post-décaissement continuent d'utiliser leur service et leurs
dates existants ; leurs règles n'ont pas été modifiées par cette évolution.
