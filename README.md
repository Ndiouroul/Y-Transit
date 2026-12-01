# y-transit — démarrage local (reconstruction)

> ⚠️ **Configuration déduite de l'arborescence.** Les fichiers source étaient
> absents. Les noms de modules, collections ArangoDB, buckets SeaweedFS et
> topics Kafka restent à confirmer.

## Ce que le projet contient

- `backend/app/` : API FastAPI (api, core, db, services, workers)
- `containers/bootstrap/` : bootstrap cœur (config, factory, init_bootstrap)
- `containers/interface/` : interface alternative
- `containers/processing/` : worker de traitement

## Bases de données

| Service | Rôle | Port hôte |
|---|---|---|
| PostgreSQL | transactions et données relationnelles | `5435` |
| ArangoDB | graphe métier (collections + arêtes) | `8532` |
| SeaweedFS (S3) | images, documents, médias | `8336` |
| Application | API / interface web | `5001` |
| Redpanda | événements de domaine | `9095` |

## Fichiers ajoutés

```
Y-Transit/
├── docker-compose.yml          # PostgreSQL + ArangoDB + SeaweedFS + Redpanda + application
├── dockerfiles/
│   └── Dockerfile              # image Python 3.12, requirements/prod.txt
├── requirements/
│   ├── base.txt                # socle commun (SQLAlchemy, Arango, boto3, Kafka, ...)
│   └── prod.txt                # -r base.txt
├── .env.example
├── .dockerignore
├── seaweedfs-s3.json           # identifiants S3 de développement
└── README.md
```

## Démarrage

```bash
cd Y-Transit
cp .env.example .env
docker compose up -d --build
```

Vérifications :

```bash
docker compose ps
curl http://localhost:8003/health
docker compose logs -f backend
```

Arrêt :

```bash
docker compose down          # conserve les volumes
docker compose down -v       # supprime les données locales
```

## Bootstrap

Le module `containers/bootstrap/` initialise, dans cet ordre :

1. attente de PostgreSQL, ArangoDB et SeaweedFS ;
2. migrations PostgreSQL (Alembic si `alembic.ini`, sinon scripts SQL) ;
3. base, collections et graphe ArangoDB ;
4. buckets SeaweedFS ;
5. topics Kafka (si `TOPICS` est renseigné) ;
6. fabrique de sessions SQLAlchemy.

Le point d'entrée appelle `initialize()` au démarrage. En cas d'échec, le
démarrage reste tolérant sauf si `BOOTSTRAP_STRICT=true`.

## Hypothèses à confirmer

- L'API est exposée avec Uvicorn (et non Gunicorn).
- Le graphe ArangoDB `reseau` et ses collections sont des hypothèses.
- Le worker `containers.processing.main` est un placeholder.

## Identifiants de développement

- PostgreSQL : `cons` / `cons` ; SeaweedFS : `cons` / `cons-secret`.
- Ces valeurs sont dupliquées dans `docker-compose.yml`, `.env.example` et
  `seaweedfs-s3.json` : les modifier ensemble.
- Si `POSTGRES_PASSWORD` change, mettre aussi `POSTGRES_DSN` à jour.

## État attendu aujourd'hui

- PostgreSQL, ArangoDB, SeaweedFS et Redpanda démarrent.
- L'application et le worker démarrent avec un point d'entrée **placeholder**
  (`/health` seulement).
- Les collections, buckets et topics réels ne seront créés qu'après
  confirmation des noms et raccordement du vrai code métier.
