# Planning DAO

## Cycle hebdomadaire

Une semaine commence le lundi et se termine au dernier jour ouvré configuré (lundi-vendredi par défaut). La base attendue est le MCR du samedi précédent, calculée par `baseline_offset_days` (2 par défaut), dans le fuseau `Africa/Tunis`. Ainsi, la semaine du 05/10/2026 au 09/10/2026 attend le snapshot `DateEOD = 2026-10-03`.

La création automatique n'a lieu qu'à partir du lundi. L'import du samedi ou du dimanche ne crée donc pas la semaine suivante. Le hook d'import MCR vérifie ensuite les conditions après chaque import et le scheduler les revérifie à l'heure configurée (07:00 par défaut). La politique `WAIT` n'utilise aucune autre date si le samedi manque. `USE_LATEST_BEFORE` autorise seulement un snapshot antérieur ou égal à la date attendue et marque la base comme approximative. Un MCR reçu tard dans la semaine déclenche la création avec ses dossiers de base, en conservant les dates et le périmètre du lundi au dernier jour ouvré.

Les dossiers, le score, la priorité, les motifs, la recommandation, l'identité DAO/agence et les valeurs de base restent figés. Les imports dont la date est postérieure à la base et au plus égale à la fin de semaine actualisent les valeurs courantes, les deltas, le niveau PAR et les signaux. Les dossiers absents du MCR courant conservent leurs dernières valeurs et portent le signal `ABSENT_DERNIER_MCR`. Les nouveaux risques restent dans l'encart hors planning. La génération quotidienne et les anciennes lignes `planning_items` restent disponibles comme historique.

Le scheduler ferme les semaines passées, fige les taux par DAO et journalise les erreurs sans interrompre l'application. `PLANNING_SCHEDULER_ENABLED` le désactive pour les tests. Les workers PostgreSQL se coordonnent par advisory lock transactionnel ; l'unicité de `week_start` protège aussi la création. Les imports de MCR existants continuent d'alimenter `loans_raw` depuis `DateEOD` ; le module n'ajoute aucun upload.

## Calendrier

Le placement unique est stocké dans `planning_week_items.scheduled_date`. `NULL` signifie « dans la liste ». `PUT /api/v1/planning/calendar/schedule` prend `week_item_id`, `expected_scheduled_date` (y compris `null`) et `scheduled_date` (date ou `null`). Chaque changement réel écrit un événement `PLACED`, `MOVED` ou `UNPLACED` dans la table append-only `planning_schedule_events`. Le rejeu d'un placement identique ne crée pas de nouvel événement ; un état devenu obsolète renvoie 409.

Seul le GP propriétaire peut placer, déplacer ou annuler un dossier. Le serveur refuse les semaines passées ou fermées, les dates passées, les jours non ouvrés ou fériés, les dossiers traités/régularisés et les ressources hors périmètre. Une capacité par jour (15 par défaut) produit un avertissement non bloquant. Les cartes permettent de saisir une action DAO avec le formulaire existant ; les actions admissibles marquent le dossier comme traité. Le menu « Planifier… » et « Remettre dans la liste » offrent l'alternative clavier/tactile au glisser-déposer HTML5.

Les responsables d'agence et régionaux disposent d'une matrice en lecture seule limitée à leur scope, avec taux de planification (placés / dossiers du planning) et taux de réalisation (traités / dossiers du planning, indépendamment du placement). Le détail d'un agent reste en consultation. `support` reçoit 403 ; une ressource hors périmètre renvoie 404.

La table historique `planning_calendar_entries` n'est jamais supprimée. La migration copie le dernier état d'un ancien placement vers la ligne hebdomadaire, y compris l'état annulé (qui reste non placé), et conserve toutes les anciennes lignes.

## Actions, filtres et export

`GET /api/v1/planning/actions` fournit le journal paginé et filtrable. Les anciennes actions restent valides ; les nouvelles actions sont liées à `week_id`/`week_item_id` quand elles appartiennent à une semaine existante. Le détail hebdomadaire offre recherche, priorité, PAR, signal, statut, pagination et export Excel. Le détail d'un dossier est ouvert depuis la liste hebdomadaire. Le dashboard présente les KPI hebdomadaires et l'analyse DAO de la semaine sélectionnée ; les vues quotidiennes héritées restent accessibles dans « Dossiers du snapshot ».

Le tableau de bord Planning conserve les indicateurs de portefeuille du MCR et les enrichit avec les valeurs courantes de la semaine sélectionnée ; les priorités affichées restent celles figées lors de la création de la semaine. Les compteurs des cartes de priorité, PAR et signaux utilisent les mêmes filtres que la liste hebdomadaire.

Les colonnes `montant_sortie_par30` restent nulles tant qu'aucune source MCR ne fournit cette valeur. Elles ne sont pas estimées ; le montant potentiel est donc affiché « — » jusqu'à ce que sa source soit définie.

La densité des lignes est un réglage global du module, mémorisé en session : « Confortable » utilise des lignes aérées et « Compacte » permet d'en afficher davantage.

## Configuration et droits

Les paramètres `baseline_offset_days`, `baseline_missing_policy`, `working_weekdays`, `holidays`, `creation_time`, `daily_capacity` et les règles d'action se configurent par le super admin dans les paramètres Planning. Les jours ouvrés et fériés utilisent `Africa/Tunis`. La création manuelle demande un snapshot explicite et confirmation au super admin.

Les nouvelles colonnes sont ajoutées de façon nullable par `add_missing_columns`; les tables sont créées par `Base.metadata.create_all`. Aucune table/colonne n'est supprimée. Le hook d'import garde l'actualisation Planning dans un savepoint : son échec n'annule pas l'import.

## Vérifications

```powershell
$env:ENVIRONMENT='development'
$env:JWT_SECRET_KEY='local-test-secret-with-at-least-32-characters'
cd backend
..\.venv\Scripts\python.exe -m pytest tests -q
$env:TEST_DATABASE_URL='postgresql+psycopg://user:password@localhost:5432/test_db'
..\.venv\Scripts\python.exe -m pytest tests\test_planning_postgres.py -q
cd ..\frontend
npm.cmd run build
```

Sans `TEST_DATABASE_URL`, le test PostgreSQL est ignoré. Utiliser une base de test dédiée : le test crée les tables applicatives.

## Scénario manuel par rôle

Préparer un MCR `DateEOD` samedi et ouvrir la semaine après lundi. Tester avec un GP propriétaire, un chef d'agence, un régional Nord, un régional Sud, un admin et un super admin.

- **GP** : glisser un dossier de la liste vers un jour ouvré ; déplacer la carte vers un autre jour ; la remettre dans la liste. Rejouer une même action et vérifier qu'il n'y a pas de doublon d'événement. Tester le menu « Planifier… » sur clavier/tactile. Une date passée, une date fériée et un dossier traité doivent être refusés. Cliquer sur une carte, enregistrer une action, vérifier qu'elle apparaît immédiatement dans « Actions DAO » et que la carte est verrouillée « Fait ».
- **Chef d'agence** : vérifier la matrice équipe, ses deux taux et le détail d'un agent en lecture seule ; tenter l'URL d'une autre agence et vérifier 404. Aucun contrôle de déplacement ne doit apparaître.
- **Régional Nord** : vérifier que seuls les agents Nord sont visibles ; tenter un agent Sud et vérifier 404. Contrôler la consultation seule.
- **Régional Sud** : répéter l'essai avec le scope Sud ; tenter un agent Nord et vérifier 404.
- **Admin** : vérifier l'accès de consultation global au dashboard/calendrier et l'absence de droits de placement (403 à l'API).
- **Super admin** : vérifier le bandeau « Base : MCR du samedi », générer manuellement une semaine après confirmation, configurer les jours/fériés et tester `WAIT` puis `USE_LATEST_BEFORE`. Les options de configuration ne donnent pas le droit de déplacer les dossiers d'un GP.
- **Tous** : importer le MCR samedi avant lundi (aucune création), ouvrir lundi (création depuis samedi exact), importer un MCR de semaine (valeurs courantes seulement), et essayer une semaine fermée.

## Points métier à valider

- Confirmer que `DateEOD` du samedi correspond bien à la clôture du samedi et que le MCR du dimanche est à ignorer.
- Confirmer les jours de travail et le calendrier annuel des jours fériés, notamment le samedi travaillé.
- Confirmer les types d'action comptés comme traités (défaut : tous sauf `NON_CONTACTE`) et la définition opérationnelle du dossier régularisé/soldé.
- La valeur `montant_sortie_par30` n'existe pas encore dans la source Planning inspectée ; sa source MCR devra être précisée si elle est attendue.
