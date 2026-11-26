# Audit des alertes e-mail Planning

Audit réalisé le 19 octobre 2026 sur l'environnement Docker local. Aucune
valeur secrète n'est reproduite dans ce document.

| Fonctionnalité | État du code | Déclencheur | Destinataires | Configuration manquante | Test effectué | Action restante |
|---|---|---|---|---|---|---|
| Alertes de réalisation J-3/J-1 du Planning | Implémenté mais non configuré | `POST /api/v1/planning/alerts/evaluate` ou passage du scheduler (`app/services/planning/scheduler.py`) | GP actif rapproché sur le nom normalisé, ou destinataire de surcharge | `SMTP_HOST` et `SMTP_FROM` ne sont pas présents dans `backend/.env` local | Inspection du code, des variables et des 354 alertes présentes : toutes `NOT_CONFIGURED`. Aucun e-mail réel envoyé | Configurer SMTP, définir un destinataire de test via `ALERT_EMAIL_OVERRIDE`, puis exécuter le test contrôlé ci-dessous |
| Construction/envoi SMTP sécurisé | Partiellement implémenté | Une alerte créée lorsque SMTP est configuré | Surcharge de test ou e-mail du GP | Serveur SMTP, expéditeur et, si requis, `SMTP_USERNAME`/`SMTP_PASSWORD` | Lecture de `app/services/planning/mail.py` : TLS/SSL sont activables et les erreurs sont persistées | Ajouter un test unitaire avec serveur SMTP simulé ; ne pas désactiver TLS |
| Relance des échecs | Implémenté mais non configuré | Scheduler toutes les minutes | Même destinataire que l'alerte | SMTP opérationnel | Lecture de `scheduler.py` et `mail.py` : délai minimal 30 min, maximum 3 tentatives | Vérifier en préproduction avec une boîte de test que le scheduler est réellement lancé |
| Historique/diagnostic d'envoi | Partiellement implémenté | À chaque tentative | N/A | Aucun outil d'observabilité externe trouvé | Champs `email_status`, `email_attempts`, dates et erreur disponibles dans `planning_alerts`; logs applicatifs disponibles | Ajouter une alerte de supervision ou un export des échecs si cela est requis métier |

## Procédure de test sûre

1. En préproduction, renseigner `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, et les identifiants éventuels dans le secret d'environnement. Conserver `SMTP_USE_TLS=true` (ou utiliser `SMTP_USE_SSL=true` lorsque le fournisseur l'exige).
2. Définir temporairement `ALERT_EMAIL_OVERRIDE` sur une boîte technique de test, jamais sur une liste réelle d'utilisateurs.
3. Redémarrer uniquement le backend pour prendre en compte la configuration, puis déclencher l'évaluation depuis un Super Admin sur une semaine contenant une alerte de test.
4. Vérifier l'API des alertes : `email_status=PENDING`, puis `SENT`; contrôler le sujet, le destinataire de surcharge, le contenu, et les compteurs de tentative.
5. Pour un test d'échec, utiliser uniquement un serveur SMTP de test contrôlé ; vérifier `FAILED`, `email_error` journalisé, puis la relance sans dépasser trois tentatives.
6. Retirer `ALERT_EMAIL_OVERRIDE` après le test et archiver le résultat. Une simulation SMTP ne prouve pas la délivrabilité ; seul un message reçu par la boîte de test la prouve.

## Variables et environnements

Les variables nécessaires sont `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`,
`SMTP_PASSWORD`, `SMTP_USE_TLS`, `SMTP_USE_SSL`, `SMTP_FROM` et
`ALERT_EMAIL_OVERRIDE`. `PLANNING_SCHEDULER_ENABLED` contrôle l'évaluation
automatique, pas l'authentification SMTP.

- Local : `backend/.env` ne contient actuellement aucune variable SMTP ; le
  comportement est donc sûr (`NOT_CONFIGURED`).
- Docker de développement : `docker-compose.yml` transmet toutes les variables
  ci-dessus avec des valeurs par défaut non configurées. Il monte les fichiers
  de référence sous `/opt/microcred-reference`.
- Production : `docker-compose.prod.yml` transmet les mêmes variables, mais ne
  fournit ni hôte SMTP ni secret. Ils doivent provenir du gestionnaire de
  secrets de l'environnement de déploiement ; les Dockerfiles runtime
  n'embarquent pas pytest ni de secret.

## Validation automatisée (19 octobre 2026)

`tests/test_planning_email.py` exécute un transport SMTP simulé, sans réseau
ni envoi réel. Le test vérifie le déclenchement de l'appel d'envoi, la
construction du message, l'utilisation d'un `ALERT_EMAIL_OVERRIDE` explicitement
autorisé, et l'enregistrement de `email_status=SENT`/`email_attempts=1` après
l'acceptation simulée par SMTP. Ce résultat ne prouve ni la délivrabilité ni la
réception par une boîte réelle.

Les alertes existantes en état `NOT_CONFIGURED` ne sont pas reprises par le
scheduler : celui-ci ne relance que les alertes `FAILED` avec moins de trois
tentatives. La configuration ultérieure de SMTP ne déclenche donc pas un envoi
automatique des 354 anciennes alertes. Toute nouvelle évaluation peut toutefois
créer de nouvelles alertes selon les règles J-3/J-1 : utiliser l'override de
test et une semaine contrôlée avant toute activation en production.

## Limites observées

Le scheduler est activé par défaut dans Docker et le code planifie les évaluations, mais aucun envoi réel n'est vérifiable sans configuration SMTP. Les seuls événements e-mail trouvés concernent les alertes Planning ; aucun autre événement métier n'a été inventorié dans le code applicatif.
