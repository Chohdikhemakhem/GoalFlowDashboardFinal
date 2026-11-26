# MicroCred Goal Flow — Architecture

Cette documentation accompagne deux vues complémentaires de l’application :

- **Architecture logique** : acteurs, modules fonctionnels, services métier, domaines de données et flux de bout en bout.
- **Architecture technique** : composants logiciels, communications, sécurité, persistance, fichiers et environnements Docker.

Les diagrammes décrivent le dépôt tel qu’il a été inspecté le **28 octobre 2026**. Ils ne contiennent ni secret, ni identifiant réel, ni donnée personnelle.

## 1. Architecture logique

### Acteurs et périmètres

Les rôles définis dans `backend/app/models/enums.py` sont :

- `SUPER_ADMIN` : administration globale, configuration, règles métier Planning, visibilité des modules et fonctions privilégiées.
- `ADMIN` : pilotage consolidé et fonctions administratives autorisées.
- `COMMITTEE_MEMBER` : consultation consolidée selon les endpoints autorisés.
- `REGIONAL_MANAGER_NORD` et `REGIONAL_MANAGER_SUD` : périmètre dérivé de la région et des agences définies côté serveur.
- `AGENCY_MANAGER` : périmètre de l’agence associée au compte.
- `PORTFOLIO_MANAGER` : périmètre de l’agent/portefeuille associé au compte.
- `SUPPORT` : accès ciblé aux fonctions d’importation et de gestion des utilisateurs ; pas d’accès général au Dashboard ou au Planning.

Le frontend masque les modules non autorisés, mais la protection effective repose sur les dépendances FastAPI `get_current_user`, `require_roles`, `require_non_support_user` et `require_module_visible`. Le service `data_scope.py` applique les restrictions agence, agent et région.

### Principaux modules fonctionnels vérifiés

- Dashboard et indicateurs de portefeuille : encours, production, PAR, qualité et performance.
- Importation MCR : `CURRENT_STATE`, `HISTORICAL_MONTH` et `SNAPSHOT`.
- Utilisateurs, comptes GP, référentiel des GP actifs, agences et matricules.
- Crédits restructurés, consolidés et portefeuille Orpheline.
- Planning : tableau de bord hebdomadaire, planning de la semaine, calendrier, actions, historique, analyse DAO, visites, ordres de mission, règles et scénarios de test.
- Objectifs, suivi de baisse PAR et objectifs de baisse PAR.
- Analyse TAEG et simulateur TEG.
- Rapports et exports Excel/PDF ; génération DOCX pour les ordres de mission.
- Configuration SUPER_ADMIN : limites ACM et visibilité centralisée des modules.
- Bonus : présent derrière un feature flag et limité au `SUPER_ADMIN` ; désactivé par défaut.

### Flux métier principal

1. Un utilisateur autorisé charge un fichier MCR Excel.
2. Le backend vérifie les colonnes, les types, les dates et le type de lot.
3. Les lignes sont persistées dans `loans_raw` et rattachées à `import_batches`.
4. Les métriques journalières, indicateurs PAR, analyses TAEG et statuts restructurés sont recalculés.
5. Les services de planning exploitent les états MCR existants pour construire priorités, semaines, visites et alertes.
6. Les requêtes de lecture sont filtrées par rôle, région, agence ou agent avant restitution.
7. Les résultats peuvent être téléchargés en Excel, PDF ou DOCX selon le module et les permissions.

La classification Orpheline utilise la liste officielle des fiches `agents` actives. Le lifecycle des agents et la présence dans un MCR sont des notions distinctes.

## 2. Architecture technique

### Frontend

| Composant | Version / rôle vérifié |
|---|---|
| React / React DOM | 19.2.6 — interface SPA et état local |
| Vite | 8.0.12 — développement et build de production |
| Recharts | 3.8.1 — graphiques métier |
| lucide-react | 1.14.0 — iconographie |
| Client HTTP | `fetch` natif avec cookies, refresh automatique, déduplication des GET et cache de session |

La navigation principale se trouve dans `frontend/src/main.jsx`. Le Planning est chargé paresseusement depuis `frontend/src/modules/planning`.

### Backend

| Composant | Version / rôle vérifié |
|---|---|
| Python | 3.12 dans les images Docker |
| FastAPI | 0.136.3 — API REST `/api/v1` |
| Uvicorn | 0.34.0 — serveur ASGI |
| Pydantic | 2.10.4 — validation et schémas |
| SQLAlchemy | 2.0.36 — ORM et transactions |
| psycopg | 3.2.3 — connexion PostgreSQL |
| pandas / openpyxl / calamine | Imports et exports Excel |
| ReportLab | Rapports PDF |
| python-docx | Ordres de mission DOCX |

Les routers API couvrent notamment `auth`, `imports`, `metrics`, `targets`, `users`, `reports`, `taeg`, `teg`, `credits-restructures`, `planning`, `mission-orders`, `complaints`, `credit-reconciliation` et `module-visibility`.

Le scheduler Planning est une tâche asyncio interne au processus FastAPI. Il vérifie les semaines toutes les 60 secondes, utilise un verrou consultatif PostgreSQL lorsqu’il est disponible, évalue les alertes et gère les nouvelles tentatives d’e-mail.

### Base de données

PostgreSQL 16 est utilisé dans Docker. Les domaines principaux sont :

- Identité : `users`, `agents`, `agencies`, `refresh_tokens`, `password_setup_tokens`.
- Imports MCR : `import_batches`, `loans_raw`, `daily_metrics`.
- Pilotage : `targets`, `par_reduction_targets`, `bonus_rules`, `bonus_results`, `module_visibility`.
- Planning : règles, générations, items, actions, visites, semaines, calendrier, alertes, matricules et ordres de mission.
- Analyses : restructurés/consolidés, TAEG, TEG, limites ACM et référentiels sectoriels.
- Audit : connexions, actions support, synchronisations lifecycle et modifications de règles.

Le backend exécute actuellement `Base.metadata.create_all()` et des migrations additives au démarrage. Le document `docs/setup.md` recommande Alembic avant les écritures de production, mais aucune configuration Alembic opérationnelle n’a été identifiée dans le dépôt.

## 3. Sécurité vérifiée

- JWT HS256 avec access token de 15 minutes et refresh token de 7 jours.
- Cookies d’authentification, rotation des refresh tokens et révocation par `session_nonce`.
- Verrouillage après échecs de connexion et expiration périodique des mots de passe.
- Autorisation par rôle et contrôle de périmètre serveur.
- Visibilité globale des modules configurable, sans remplacer les contrôles de rôles.
- CORS configuré par environnement.
- En-têtes CSP, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy` et `Permissions-Policy`.
- Secrets requis par variables d’environnement ; aucune valeur de secret n’est documentée ici.
- Journalisation applicative et tables d’audit ciblées.

## 4. Imports, fichiers et exports

### Entrées confirmées

- Fichiers MCR Excel.
- Fichiers de contrats restructurés et d’échéanciers.
- Référentiel GP actif Excel.
- Fichier de matricules agents monté en lecture seule.
- Modèle Word d’ordre de mission monté en lecture seule.

### Sorties confirmées

- Rapports Excel et PDF.
- Exports Planning, TAEG, Orpheline, utilisateurs et rapprochements.
- Ordres de mission DOCX stockés dans un répertoire/volume dédié.
- Alertes e-mail Planning via SMTP uniquement lorsqu’il est configuré.

Le dépôt ne configure ni stockage objet ni bus de messages externe.

## 5. Environnements

### Développement local confirmé

| Service | Port hôte | Exécution |
|---|---:|---|
| Frontend Vite | 5173 | Node 22, rechargement développement |
| Backend FastAPI | 8000 | Uvicorn avec `--reload` |
| PostgreSQL | 5432 | `postgres:16-alpine`, volume `pgdata` |
| Adminer | 8080 | Interface d’administration locale |

### Production-style configurée

- Frontend construit par Node 22 puis servi par `nginxinc/nginx-unprivileged:1.29-alpine` sur le port 8080.
- Backend Python 3.12 non-root, Uvicorn sur le port 8000, sans `--reload`.
- PostgreSQL 16 avec volume `pgdata_prod`.
- Volume persistant `mission_order_storage_prod`.
- Secrets et paramètres injectés par variables d’environnement.
- Documentation OpenAPI désactivée lorsque `ENVIRONMENT=production`.

Cette configuration est une pile Docker de production, pas la preuve d’un environnement de production effectivement déployé.

### À confirmer

- Windows Server 2019 et IIS : aucune configuration IIS, aucun `web.config` et aucune automatisation de déploiement IIS n’ont été trouvés.
- Reverse proxy TLS externe : recommandé dans `docs/setup.md`, mais non configuré dans le dépôt.
- Sauvegardes PostgreSQL automatisées, haute disponibilité, supervision centralisée et gestion externe des secrets.
- Topologie réseau, nom DNS, certificats et règles pare-feu de l’environnement cible.
- Serveur SMTP réel et politique de délivrabilité.

## 6. Livrables et régénération

Les fichiers SVG sont les masters vectoriels. Les fichiers Mermaid fournissent une source alternative plus simple pour les mises à jour conceptuelles. Le script Python est la source exacte des rendus présentés.

```text
docs/architecture/
├── architecture_logique.svg
├── architecture_logique.png
├── architecture_logique.pdf
├── architecture_logique.mmd
├── architecture_technique.svg
├── architecture_technique.png
├── architecture_technique.pdf
├── architecture_technique.mmd
├── generate_architecture_diagrams.py
└── ARCHITECTURE.md
```

Régénération depuis la racine du projet :

```powershell
py -3.13 docs/architecture/generate_architecture_diagrams.py
```

Le script requiert Python et PyMuPDF (`pymupdf`) dans l’environnement de documentation. Il n’ajoute aucune dépendance à l’application et ne contacte ni l’API ni la base de données.

## 7. Sources du dépôt utilisées

- `frontend/package.json`, `frontend/src/main.jsx`, `frontend/src/api.js`, modules Planning et `frontend/nginx.conf`.
- `backend/requirements.txt`, `backend/app/main.py`, routers API, dépendances d’autorisation, services métier, modèles SQLAlchemy et configuration.
- `backend/Dockerfile*`, `frontend/Dockerfile*`, `docker-compose.yml`, `docker-compose.prod.yml`.
- `README.md`, `docs/setup.md`, `docs/architecture.md` et la suite de tests backend.

Les fichiers `.env` réels, journaux, dumps et données métier n’ont pas été intégrés aux diagrammes.
