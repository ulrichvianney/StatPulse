# ADR 0021 — Rôle PostgreSQL applicatif sans droit de propriétaire

- **Statut** : proposé (recommandation ; mise en œuvre à planifier)
- **Date** : 2026-12-31
- **Issue** : #150 (suite de la revue #32, issue #33)

## Contexte

Aujourd'hui, l'API, le worker, la CLI et les migrations se connectent tous avec le même rôle,
`POSTGRES_USER` du `.env` (`infra/compose.prod.yml`, ancre `database`). L'image officielle
`postgres:16` crée ce rôle en **superutilisateur**, et c'est lui qui possède toutes les tables.

Les triggers d'ajout seul (`refuse_modification`, ADR 0004) protègent `predictions`,
`prediction_ledger`, `ledger_daily_hashes`, `feature_snapshots`, `prediction_settlements`,
`ledger_publications`, `audit_log` et `account_deletions`, ainsi que les cinq tables de la
chaîne copiées dans le schéma `demo` (`feature_snapshots`, `predictions`, `prediction_ledger`,
`ledger_daily_hashes`, `prediction_settlements`). `server_role` a ses propres triggers
(`server_role_refuse_change`). Mais le propriétaire d'une table peut écrire
`ALTER TABLE … DISABLE TRIGGER`, puis la modifier ou la vider. L'ADR 0004 l'assume déjà : les
triggers empêchent surtout les accidents, la vraie preuve reste la chaîne de hashes et son
ancrage externe (ADR 0010).

Il reste un écart : une faille de l'API ou du worker (injection SQL, dépendance compromise)
aurait aujourd'hui tous les droits du propriétaire. Elle pourrait réécrire le journal, ou
supprimer des tables. L'ancrage externe montrerait la réécriture après coup, sans l'empêcher.

## Décision recommandée

### Deux rôles

| Rôle | Utilisé par | Droits |
|---|---|---|
| `POSTGRES_USER` (propriétaire, inchangé) | service `migrate` (dont `statpulse server claim`), `deploy.sh`, `backup.sh`, `restore.sh`, `switch-to-production.sh`, `statpulse demo reset` | propriétaire des bases, schémas et tables |
| `statpulse_app` (nouveau) | `api`, `worker`, CLI d'exploitation courante (le site passe par l'API) | `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`, propriétaire de rien |

### Droits de `statpulse_app`

- **Tables en ajout seul** (liste ci-dessus, plus `model_versions` dans `public` et `demo`) :
  `SELECT, INSERT` seulement ; `server_role` : `SELECT` seul. Les triggers restent en place : ils servent alors de seconde barrière, et
  `statpulse_app` ne peut pas les désactiver (seul le propriétaire en a le droit). Le registre
  des modèles devient ainsi en ajout seul, comme le demande #33, sans nouveau trigger.
- **Autres tables** : `SELECT, INSERT, UPDATE, DELETE`, sans `TRUNCATE`, `REFERENCES` ni
  `TRIGGER`.
- **Séquences** : `USAGE, SELECT`.
- **Schémas `public` et `demo`** : `USAGE` seul, sans `CREATE`. `REVOKE CREATE ON SCHEMA public
  FROM PUBLIC` est déjà la règle par défaut depuis PostgreSQL 15.
- **Base** : `CONNECT` sur la base du mode en service seulement (`STATPULSE_DATABASE`, ADR 0020).
  `CONNECT` étant accordé à `PUBLIC` par défaut, il faut un `REVOKE CONNECT … FROM PUBLIC` sur
  chaque base, y compris celles créées par `deploy.sh` et `switch-to-production.sh`.
- Les droits ne sont pas écrits dans les migrations : le rôle n'existe pas sur une base neuve
  (premier déploiement, répétition, CI, tests). Un script SQL idempotent, rejoué après chaque
  migration et chaque restauration, donne les droits de base à toutes les tables, puis retire
  `UPDATE, DELETE` aux tables en ajout seul, qu'il retrouve par leurs triggers (`pg_trigger`) :
  une nouvelle table en ajout seul est couverte sans qu'on ait à l'ajouter à une liste. Un test
  le vérifie.

Les verrous consultatifs (`pg_try_advisory_lock`, journal et tâches planifiées) et
`SET TRANSACTION READ ONLY` (backtest) ne demandent aucun droit particulier.

### Opérations qui restent au propriétaire

- **Migrations** : le service `migrate` garde `POSTGRES_USER`. Les services `api` et `worker`
  reçoivent une `DATABASE_URL` construite avec `statpulse_app`.
- **`statpulse demo reset`** : il suspend les triggers du schéma démo et le vide (`TRUNCATE`).
  Deux possibilités : le lancer avec la `DATABASE_URL` du propriétaire (comme `migrate`), ou
  créer une fonction `SECURITY DEFINER` qui appartient au propriétaire, n'agit que sur le schéma
  démo, refuse une base marquée `production` (`server_role`), et que `statpulse_app` peut
  exécuter. La première possibilité est la plus simple, c'est elle qui est recommandée.
- **`statpulse server claim`** : il verrouille `server_role` (`LOCK TABLE … IN EXCLUSIVE MODE`,
  qui exige plus que `SELECT, INSERT`). Il passe déjà par le service `migrate` (`deploy.sh`,
  `restore.sh`), donc par le propriétaire.
- **Sauvegarde et restauration** : `pg_dump` et `pg_restore` restent faits avec le propriétaire,
  avec `--no-acl` en plus de `--no-owner` : une restauration sur un serveur neuf, où
  `statpulse_app` n'existe pas encore, ne s'arrête pas sur un `GRANT`. Les droits sont ensuite
  réappliqués par le script SQL.
- **Procédures** : `statpulse demo reset` passe aujourd'hui par `server/compose.sh exec api`. Il
  faudra mettre à jour `docs/exploitation/` (production, lancement, répétition) lors de la mise
  en œuvre.

### Secrets

Le mot de passe de `statpulse_app` est un secret de plus dans le `.env` du serveur
(`POSTGRES_APP_PASSWORD`, sans valeur dans `.env.example`). Le propriétaire du produit le place
lui-même, comme les autres. Le rôle est créé par `deploy.sh` (idempotent, sans afficher le
mot de passe) ; les `GRANT` sont dans un fichier SQL versionné, sans aucun secret.

## Mise en œuvre (à planifier)

1. Script SQL des droits (`infra/server/db-roles.sql`) et création du rôle dans `deploy.sh`
   (avant le script SQL), rejoués après les migrations et après chaque restauration ;
   `--no-acl` dans `backup.sh` et `restore.sh`.
2. `compose.prod.yml` : une ancre `database` par rôle (application ou propriétaire).
3. Tests sur une base jetable : avec `statpulse_app`, `UPDATE`, `DELETE`, `TRUNCATE` et
   `ALTER TABLE … DISABLE TRIGGER` sont refusés sur chaque table en ajout seul (« permission
   denied » ou « must be owner »), et un cycle complet (ingestion, pronostic, publication,
   règlement, scellement, `ledger verify`) passe.
4. Essai dans la répétition générale (`infra/rehearsal/`) : déploiement, sauvegarde,
   restauration et bascule de la démo vers la production avec les deux rôles.

## Conséquences

- Une faille de l'API ou du worker ne pourrait plus désactiver un trigger, réécrire le journal ni
  supprimer une table. Elle pourrait encore ajouter des lignes ; toute ligne ajoutée au journal
  entre dans la chaîne de hashes, donc reste visible et vérifiable.
- Le superutilisateur et le propriétaire gardent tous les droits : la protection contre
  l'administrateur de la base reste la chaîne de hashes et son ancrage externe (ADR 0004,
  ADR 0010).
- Un secret de plus à gérer, une étape de plus dans le déploiement et la restauration.
