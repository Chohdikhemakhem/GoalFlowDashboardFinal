# Campagne QA isolée

Cette procédure ne doit jamais être exécutée avec `docker-compose.yml`. Elle
utilise exclusivement `docker-compose.qa.yml`, la base `microcred_qa`, le
volume `microcred_qa_pgdata`, le réseau interne `microcred_qa_internal` et les
ports locaux 18000, 15173 et 5432. Aucun service QA ne démarre un seed, une
migration, une initialisation ou le scheduler Planning.

## Prérequis

Créer hors du dépôt un fichier d'environnement QA dédié à partir de
`qa.env.example`. Il contient uniquement les secrets QA, notamment
`POSTGRES_PASSWORD`, `DATABASE_URL` et `JWT_SECRET_KEY`. Il ne doit jamais
être `backend/.env` ni une configuration de développement ou de production.

## Démarrage approuvé

```powershell
$env:QA_ENV_FILE = "C:/microcred-qa-secrets/microcred-qa.env"
docker compose -f docker-compose.qa.yml up --build -d
docker compose -f docker-compose.qa.yml ps
```

Le réseau QA est interne et le PostgreSQL QA est exposé exclusivement sur
`127.0.0.1:5432`. Les volumes et les services du compose normal ne sont pas
partagés.

## Seed synthétique explicite

Le seed est une opération distincte et volontaire :

```powershell
docker compose -f docker-compose.qa.yml exec qa-backend python scripts/qa_seed.py --confirm-qa-seed
```

Le script refuse toute URL qui n'est pas PostgreSQL, qui ne cible pas exactement
la base `microcred_qa`, ou qui ne pointe pas vers `qa-db` ou une boucle locale.
Il génère uniquement des agences, utilisateurs, clients, crédits, objectifs et
comptes synthétiques préfixés `QA`.

## Nettoyage autorisé

Le nettoyage ne doit être exécuté qu'après validation explicite et uniquement
contre la pile QA :

```powershell
docker compose -f docker-compose.qa.yml down -v
```
