# ADR 0015 — Production sur un VPS : images, HTTPS, sauvegardes, surveillance, déploiement

- Statut : accepté
- Date : 2026-12-27
- Issue : #74 (phase 6, étape 1)

## Contexte

La bêta fermée (Afrique francophone) tourne sur **un seul serveur** : VPS Hostinger KVM,
Ubuntu 24.04, en Europe, avec Docker. Il faut le site, l'API et le back-office en HTTPS,
PostgreSQL et Redis inaccessibles depuis Internet, un serveur durci, des sauvegardes hors
serveur réellement restaurables, des alertes quand quelque chose ne tourne pas, et un
déploiement reproductible. Les instantanés Hostinger ne suffisent pas : même fournisseur,
pas de rétention maîtrisée ni de chiffrement de notre côté.

Le serveur est administré par le propriétaire du produit : il lance lui-même les scripts
préparés ici. Aucun secret ne passe par le dépôt ni par l'agent qui écrit le code.

## Décision

### Architecture (`infra/compose.prod.yml`)

- **Caddy** est le seul service qui publie des ports (80, 443 et 443/udp) ; HTTPS automatique
  (Let's Encrypt) pour `SITE_DOMAIN` (site, track record, `/admin`) et `API_DOMAIN` (`/v1`).
  HSTS, pas de journal d'accès (aucune IP de visiteur gardée par le proxy).
- Sur `API_DOMAIN`, `/v1/admin/*` répond 404 : le back-office ne passe que par le relais du
  site, qui signe l'adresse du visiteur (ADR 0013).
- Réseaux : `edge` (Caddy, site, API, worker ; accès sortant) et `data`, **interne** (sans
  accès à Internet) pour PostgreSQL et Redis, sans aucun port publié. Docker contourne UFW
  pour les ports publiés : ne jamais en ajouter à ces deux services.
- `api` (uvicorn, 2 processus), `worker` (Celery avec Beat intégré, **une seule** instance),
  `web` (Next.js en sortie autonome), `postgres:16`, `redis:7` (AOF), et `migrate` (Alembic,
  lancé à chaque déploiement). Le site ne reçoit que ses quatre variables, pas le `.env`.

### Images

- Construites par la CI, jamais sur le serveur : `ghcr.io/<propriétaire>/statpulse-{api,worker,web}`
  étiquetées `vX.Y.Z` et `sha-<commit>` ; pas d'étiquette `latest`.
- `SITE_URL` est lu au build du site (pages pré-rendues, sitemap) : variable du dépôt GitHub.
  L'adresse publique de l'API est lue à l'exécution.
- Les PR construisent les trois images sans les pousser (Dockerfile cassé visible tout de suite).

### Mode production

`STATPULSE_MODE=production` (choisi par `STATPULSE_SERVER_MODE` du `.env` depuis l'ADR 0020,
qui ajoute la démonstration sur le serveur) : chaîne de journal normale et
`statpulse_production` vrai. Le mode démo est alors refusé partout : démarrage de l'API,
commandes `statpulse demo …`, et `ledger verify` ne vérifie que la chaîne de production.
`/health` répond 503 si la base est injoignable (contrôle externe et `deploy.sh`).

`STATPULSE_BEAT_ENABLED=false` à la mise en service : sans historique, les pronostics publiés
au journal immuable ne seraient pas calibrés. Les tâches planifiées démarrent une fois
l'historique repris (plan Pro) ; la surveillance, elle, tourne dès le premier jour.

`APP_ENV=beta` pendant la bêta : les achats de test (TestFlight, test interne Play) arrivent
comme événements RevenueCat `SANDBOX`, ignorés quand `APP_ENV=production`. On passe à
`production` au lancement public.

### Déploiement (`.github/workflows/deploy.yml`, `infra/server/deploy.sh`)

1. Un tag `vX.Y.Z` sur un commit de `main` lance la CI complète (`ci.yml` réutilisé), puis la
   construction et la poussée des images.
2. Le job `deploy` (environnement GitHub `production`, relecteur obligatoire) se connecte en
   SSH avec une clé **limitée par commande imposée** (`statpulse-ssh-gate`, propriété de root) :
   connexion au registre avec le jeton éphémère du job, dépôt d'une liste blanche de fichiers
   (Compose, Caddyfile, scripts) dans `incoming/`, chacun gardé seulement si son empreinte
   SHA-256 correspond, puis `deploy <tag>`, qui les met en place sous le verrou des
   déploiements avant de lancer `deploy.sh`. Un job interrompu avant `deploy` ne change rien
   sur le serveur. Pas de shell.
3. `deploy.sh` : vérifie le Caddyfile, tire les images, sauvegarde la base (`pre-<tag>`),
   applique les migrations, redémarre, recharge Caddy, attend la santé des conteneurs puis
   `https://API_DOMAIN/health`. En cas d'échec, `compose.prod.yml` et le Caddyfile de la
   version précédente sont remis en place et, si les conteneurs avaient redémarré, ils
   reviennent à cette version ; les scripts de `server/` gardent leur nouvelle version, qui
   doit donc fonctionner avec la précédente. Un seul déploiement à la fois (verrou, pris par
   la commande imposée et gardé par `deploy.sh`) ; une coupure SSH ne l'interrompt pas
   (journal complet dans `deploy-logs/`).

**Migrations compatibles avec la version précédente** (expand/contract) : le retour arrière
ne défait pas les migrations. Une suppression de colonne se fait en deux versions (le code
cesse de l'utiliser, puis la migration la retire). Une migration fautive se corrige vers
l'avant, par une migration corrective dans une nouvelle version : restaurer la sauvegarde
`pre-<tag>` effacerait les lignes du journal écrites depuis, ce que `restore.sh` refuse.

**Retour arrière** : automatique si une étape échoue ; sinon *Run workflow* sur le tag
précédent (images déjà construites, ni CI ni construction) ; ou, sur le serveur, les
fichiers de la version gardés dans `releases/` puis `server/deploy.sh vX.Y.Z` (les images de
la version précédente restent sur le serveur).

**Frontière de confiance** : la clé de CI n'ouvre pas de shell, mais les fichiers qu'elle
dépose sont exécutés par un utilisateur du groupe `docker`, donc équivalent root. Pouvoir
pousser un tag sur `main` et faire approuver l'environnement `production` revient à contrôler
le serveur : relecteur obligatoire, règle de tags `v*` et protection de `main` et `develop`
font partie du dispositif.

### Durcissement (`infra/server/bootstrap.sh`, idempotent)

Utilisateur `deploy` (clé SSH uniquement, `sudo` avec mot de passe), SSH sans mot de passe ni
root (`AllowUsers deploy`), UFW (22, 80, 443), fail2ban sur SSH, mises à jour de sécurité
automatiques (redémarrage à 05:30 UTC si nécessaire), fuseau UTC, Docker avec journaux bornés,
`/opt/statpulse/.env` et `backup.env` en 600, timer de sauvegarde. Après le premier passage,
le script se relance depuis `deploy` avec `sudo`. Le port SSH reste 22 : avec les clés seules
et fail2ban, le déplacer n'ajoute presque rien et complique les accès de secours.

### Sauvegardes (`infra/server/backup.sh`, `restore.sh`)

- `pg_dump` (format personnalisé) chiffré avec **age** pour une ou plusieurs clés publiques :
  la clé privée ne va jamais sur le serveur. Un serveur compromis ne peut pas relire les
  sauvegardes déjà envoyées.
- Copie par **rclone** vers un stockage objet compatible S3 hors Hostinger, chaque nuit vers
  00:45 UTC (timer systemd), après le scellement et la publication de la veille, et avant
  chaque migration ; rétention 30 jours, ou règle de cycle de vie du bucket avec une clé sans
  droit de suppression (`BACKUP_RETENTION_DAYS=0`). `backup.env` est lu sans être exécuté
  (`infra/server/lib.sh`).
- Battement de cœur après chaque sauvegarde réussie (`/fail` en cas d'échec).
- Restauration toujours d'abord dans une base de test, avec comptage des lignes et
  `statpulse ledger verify`. Remplacement de la production seulement avec
  `--replace-production` : restauration et vérification dans une base à part pendant que la
  production tourne, refus si la production a des lignes de journal absentes de la sauvegarde
  ou un journal illisible (sauf `--accept-ledger-loss`) et pendant un déploiement (verrou de
  `deploy.sh`), puis bascule par renommage ; l'ancienne base est gardée. La CI rejoue à
  chaque PR sauvegarde, rétention, restauration, refus (déploiement en cours, mauvaise clé,
  perte du journal) et remplacements simple et forcé sur une base synthétique, avec le
  fichier Compose de production.
- Objectifs : perte de données au plus 24 h (moins après un déploiement), remise en service
  d'environ une heure sur un nouveau serveur.

### Surveillance

- Tâche `statpulse.watchdog` du worker, toutes les 5 minutes, en heure réelle : tâche
  planifiée en échec, interrompue (restée « en cours » plus d'une heure) ou absente depuis
  trop longtemps, quota API-Sports au-delà de 80 %, jour non scellé après 00:45 UTC, jour
  scellé non publié après 01:15 UTC (si la publication est configurée), disque au-delà de
  80 % (vu du conteneur : le disque de Docker sur l'hôte). Une synchronisation nocturne dont
  tous les appels fournisseur échouent est notée en échec.
- En production, elle tourne même quand les tâches planifiées sont coupées
  (`STATPULSE_BEAT_ENABLED=false`) : seuls les contrôles des tâches sont alors suspendus.
- Alertes par e-mail (SMTP de l'ADR 0014) et Telegram, chaque voie indépendamment ; rappel
  toutes les 6 heures tant que le problème dure, puis message « résolu ». Tant qu'aucune voie
  n'a abouti, l'alerte repart au passage suivant. État dans Redis.
- **Battement de cœur** à chaque passage vers un service externe (Healthchecks.io ou
  compatible) : worker, Beat, Redis ou serveur arrêtés, plus de battement, c'est ce service
  qui alerte. C'est ce qui couvre « le worker est arrêté ».
- Contrôle externe de disponibilité de `https://API_DOMAIN/health` et du site (UptimeRobot
  ou équivalent).

## Conséquences et limites

- Un seul serveur : pas de haute disponibilité ; quelques secondes d'interruption à chaque
  déploiement (redémarrage des conteneurs).
- Beat est intégré au worker : ne jamais lancer deux workers.
- Après une restauration de la production, les pronostics postérieurs à la sauvegarde sont
  perdus. Les jours déjà publiés dans le dépôt public ne sont jamais réécrits : un écart se
  signale par une note d'incident publique et motivée, comme toute correction (règle 3).
- `.env` n'est pas sauvegardé par le serveur : en garder une copie hors ligne (gestionnaire
  de mots de passe). `EMAIL_HASH_KEY` et `ADMIN_SECRET_KEY` perdues = empreintes d'adresses
  et secrets TOTP inutilisables.
- Images privées par défaut : sur le serveur, le retour arrière sans GitHub se limite à la
  version précédente.

## Alternatives écartées

- **Build sur le serveur** : demandé explicitement non (reproductibilité, charge du serveur).
- **Kubernetes, Swarm** : disproportionnés pour un serveur.
- **Instantanés Hostinger seuls** : même fournisseur, pas de chiffrement de notre côté.
- **Watchtower** (mise à jour automatique des images) : contourne la CI et les migrations.
- **Traefik** : Caddy fait la même chose en quelques lignes.
- **restic / borg** : utiles pour des fichiers ; pour un dump unique, age + rclone suffisent
  et se restaurent avec deux outils standard.
