# Y-Transit — état de l'implémentation

Réécriture complète de `README.md` sur l'architecture commune Cons (Flask 3, SQLAlchemy 2, PostgreSQL,
service comptable indépendant), code dans `app/`. Les anciens dossiers `backend/`, `containers/` et
`requirements/base.txt|prod.txt` ne sont plus utilisés (conservés tant qu'ils n'ont pas été archivés).

## Démarrage

```bash
cp .env.example .env      # remplir tous les secrets (voir commentaires)
docker compose up -d --build --remove-orphans
# application : http://127.0.0.1:${APP_PORT:-5002}  (à placer derrière un reverse proxy HTTPS)
```

`bootstrap` s'exécute une fois : schéma opérationnel, règles versionnées v1, compte d'administration (`DASH_*`),
rôle PostgreSQL `ytransit_outbox_reader` (SELECT sur `outbox_events` uniquement), schéma comptable.
Données de démonstration : `SEED_DEMO=true` (Dakar/Thiès, 9 communes, 9 coursiers, mot de passe `DEMO_PASSWORD`).

Commandes : `flask --app wsgi ytransit tick | seed | create-partner <nom> | replay-compensation <id>`.

Tests (31) : `docker run --rm -u 0 -v "$PWD/app:/src:ro" -w /src -e PYTHONPATH=/src y-transit/app:dev sh -c "pip install pytest && python -m pytest tests"`.
Sur PostgreSQL : ajouter `TEST_PG_URL` et `TEST_PG_ACC_URL` (bases jetables, schéma réinitialisé à chaque test).

## Services

| Service | Rôle |
|---|---|
| `web` | Application + API partenaires `/api/v1`, publiée sur 127.0.0.1 uniquement |
| `worker` | Toutes les 10 s : expiration des offres, distribution des files, webhooks, blocs de compensation ; quotidien : cycles, compensations, régulation, prévisions, purges |
| `accounting` / `accounting-worker` | Comptabilité indépendante (outbox en lecture seule, journal chaîné SHA-256, clôtures signées HMAC) |
| `postgres`, `accounting-db`, `redis`, `seaweedfs` (profil `s3`) | Bases séparées sans port publié, limiteurs de débit, stockage objet |

Réseaux internes, conteneurs non-root en lecture seule, `cap_drop: ALL`, secrets obligatoires (`${VAR:?}`),
refus de démarrer en production avec une configuration faible.

## Fonctionnalités (README.md)

- **Territoire** : régions → départements → communes (unité de régulation : densité, recrutement, Direct Offers,
  point relais) → secteurs (indices d'accessibilité/activité). Historique des changements de densité.
- **Coursiers** : inscription par lien email (commune ouverte ou recommandation), activation, profil et pièces
  (validées par extension + signature + taille, jamais publiques), vérification par l'exploitation dans la
  limite de densité, états (disponible, pause, indisponible, en livraison…) avec historique des périodes.
- **Groupes** : création motivée, secteurs, responsable, affectation, santé et ratio commercial
  (packages payants / membres), signalement de problèmes par le responsable.
- **Packages et quotas** : grille Classic → p20000 versionnée ; quota mensuel, compensations, Direct Offers ;
  consommation à la présentation de l'offre uniquement (registre `offer:<id>`, idempotent) ; upgrade proposé
  selon l'éligibilité (fiabilité, ancienneté, sanctions), suspendable.
- **Distribution** : candidats éligibles (commune, secteur, capacité, charge, transport, quota), classement
  pondéré (distance, équité contractuelle, fiabilité, capacité), une offre à la fois par coursier et par segment
  (index uniques partiels), 45 s pour présenter / 90 s pour répondre, redistribution, escalade, segmentation par
  point relais au-delà de la distance maximale. Chaque décision est enregistrée et expliquée.
- **Course** : arrivée, prise en charge par code expéditeur (ou code relais), livraison par code destinataire,
  échec motivé, suivi GPS, lien d'évaluation à usage unique, paiement à la livraison (encaissé, remis, reversé).
- **Compensation contrefactuelle** : min(plafond, max(0, Q − A − I − S − E)), cas A–E, libération par blocs
  de 5 après épuisement du quota, expiration, rejeu vérifiable.
- **Paiements** : Wave / Orange Money confirmés par webhook HMAC, espèces et confirmation manuelle par une autre
  personne, remboursement justifié, achats Direct Offers.
- **Qualité** : incidents et litiges, sanctions graduées avec contestation (décision par une autre personne),
  modération des évaluations, recommandations de nouveaux coursiers.
- **Régulation et prévisions** : capacité par commune, ouverture/fermeture du recrutement, propositions
  d'augmentation de densité (validées), prévisions 7 jours (moyenne mobile par jour de semaine + tendance).
- **API partenaires** : enveloppe uniforme, clé `client_id.secret` (HMAC stocké), permissions, Idempotency-Key,
  limite de débit par partenaire, isolation (404 hors périmètre), webhooks signés `t=,v1=` avec reprises et
  protection SSRF, journal des requêtes (purgé à 30 jours).
- **Rôles** : admin, responsable d'exploitation, gestionnaire territorial (département ou commune, filtrage
  appliqué aux pages, actions et fichiers), comptable, support.
- **Comptabilité** : livraisons facturées, packages, Direct Offers, remboursements, paiements à la livraison,
  règlements partenaires, charges ; tableau de bord, rapports par commune/partenaire/catégorie, journal,
  contre-passations, écritures manuelles justifiées, déclarations de trésorerie, anomalies, clôtures.

## Vérifications

- 31 tests verts sur SQLite et sur PostgreSQL 16.
- Pile complète lancée dans un projet compose isolé : API → offre → acceptation → retrait → livraison →
  écriture « Livraison facturée » dans le journal comptable ; toutes les pages console et coursier en 200.
- Revue de sécurité : CSP sans script inline, CSRF, redirections internes uniquement, fichiers privés contrôlés,
  clé partenaire jamais journalisée, `SECRET_KEY` faible de l'ancien `.env` remplacée (sauvegarde hors projet).
