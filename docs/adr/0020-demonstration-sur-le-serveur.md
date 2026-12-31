# ADR 0020 — Démonstration sur le serveur, puis bascule vers la production

- Statut : accepté
- Date : 2026-12-31
- Issue : #133 (phase 6 bis)

## Contexte

Avant d'acheter le plan Pro d'API-Sports, le propriétaire veut une vraie démonstration en
ligne : la pile de production sur le VPS (mêmes images, Caddy, HTTPS, sauvegardes,
surveillance), mais en mode démo (ADR 0006), sur les saisons du plan gratuit. Cette démo ne doit
jamais se mélanger à la production : ni sa base, ni son journal, ni ses sauvegardes, ni ses
hashes. Le jour venu, elle s'arrête et la production démarre sur une base neuve, par une commande
déjà répétée.

Jusqu'ici `compose.prod.yml` imposait `STATPULSE_MODE=production` (ADR 0015).

## Décision

### Mode choisi explicitement

- `STATPULSE_SERVER_MODE` dans le `.env` du serveur, **obligatoire** : `demo` ou `production`.
  `compose.prod.yml` le passe tel quel en `STATPULSE_MODE` et ajoute `STATPULSE_SERVER=true`.
  Aucune valeur par défaut : un `.env` qui l'oublie fait échouer le déploiement.
- `deploy.sh` choisit la base : `POSTGRES_DB` en production, `<POSTGRES_DB>_demo` en démonstration
  (créée au premier déploiement), et écrit mode et base dans `release.env` (`SERVER_MODE`,
  `STATPULSE_DATABASE`), que suivent `compose.sh`, `backup.sh` et `restore.sh`.
- Un changement de mode par simple déploiement est refusé : la production ne repasse jamais en
  démonstration, et la démonstration ne passe en production que par
  `server/switch-to-production.sh`. La CI ne connaît pas le mode : elle déploie une version, le
  serveur garde le sien.

### Rôle de la base

- Table `server_role` (migration 0020) : une ligne, `production` ou `demo`, jamais modifiée ni
  supprimée (triggers UPDATE, DELETE, TRUNCATE).
- `deploy.sh` la marque après les migrations (`statpulse server claim --role <mode>`). Refus si la
  base est marquée pour l'autre usage, ou si une base non marquée contient déjà des données de
  l'autre usage (lignes du schéma `demo` ou horloge démo pour la production, journal de
  production pour la démo).
- L'API et le worker du serveur vérifient le rôle au démarrage (`statpulse_core.server_role`) : une
  pile démo branchée sur la base de production, ou l'inverse, ne démarre pas (le déploiement
  échoue au contrôle de santé et revient en arrière). Les commandes `statpulse` qui écrivent font
  la même vérification (`ledger verify` et `server claim|status` exceptés). Hors serveur (poste,
  tests), aucune vérification.
- `restore.sh --replace-production` avec une sauvegarde d'avant ce rôle (non marquée) : migrations
  puis marque `production` sur la restauration AVANT la bascule ; refusée (la base contient de la
  démo), la production reste en place, jamais remplacée par une base que l'API refuserait.
  La chaîne vérifiée après une restauration est celle du rôle de la sauvegarde.

### Démonstration sur le serveur

- Même pile, mêmes images, même Caddy et même surveillance (`statpulse.watchdog`, battement de
  cœur). Le worker suit le planning démo (tick par minute, notifications) **quel que soit**
  `STATPULSE_BEAT_ENABLED`, qui reste à `false` dans le `.env` pour la future production.
- Données : backfill du plan gratuit (saisons 2022 à 2024), puis `statpulse demo start|advance|status`.
  L'app et le site affichent le bandeau « Démo » (`meta.mode`, ADR 0006) ; seule la chaîne démo
  reçoit des pronostics.
- Aucune publication des hashes : `ledger publish` et la tâche refusent sur un serveur de
  démonstration, et la surveillance n'attend aucune publication.
- `APP_ENV=production` est refusé en démonstration : les achats restent des achats de test.
- Les hôtes de fournisseur remplacés (simulateur) sont refusés comme en production : la clé
  API-Sports de la démonstration est réelle.
- Sauvegardes chiffrées comme en production, dans `BACKUP_REMOTE/demo` et nommées
  `statpulse-<date>-demo-<étiquette>` : `restore.sh --latest` ne lit que le dossier du mode en
  service. En démonstration, `restore.sh` ne restaure qu'en base de test ; en production, une
  sauvegarde marquée `demo` ne remplace jamais la base de production.

### Bascule (`server/switch-to-production.sh`)

1. Vérifie : démonstration en service, `STATPULSE_BEAT_ENABLED=false`, base de production vierge
   (ou déjà marquée `production` par une bascule interrompue).
2. Arrête site, API et worker ; sauvegarde la démonstration hors serveur (`fin-de-demo`).
3. Vide Redis (cache des réponses de l'API, files Celery, état des alertes).
4. Passe `STATPULSE_SERVER_MODE=production` et lance `deploy.sh <version en service> --from-demo` :
   pas de sauvegarde avant migration (base neuve), migrations, rôle `production`, santé jusqu'au
   `/health` public. `--from-demo` n'est accepté qu'avec le jeton de la bascule (fichier
   `.switch-token` et variable `STATPULSE_SWITCH_TOKEN`) : lancé à la main, il est refusé.
5. Supprime la base de démonstration, puis vérifie : plus aucune base `*_demo`, rôle `production`,
   aucune donnée de démonstration (`statpulse server status --expect production --no-demo-data`).

Un échec avant la suppression remet la démonstration en service telle quelle (`.env` et
`release.env` d'avant, base intacte). Après la suppression, le seul retour arrière est la
sauvegarde `fin-de-demo`, restaurable en base de test.

## Conséquences

- Les comptes créés pendant la démonstration disparaissent à la bascule (base supprimée) : les
  testeurs recréent leur compte en production. L'ingestion du plan gratuit aussi : la production
  repart du backfill du plan Pro (section 13 de `docs/exploitation/production.md`).
- Le serveur existant doit relancer `bootstrap.sh` pour que la commande imposée accepte le nouveau
  script ; aucun serveur réel n'existe encore.
- Le dossier `BACKUP_REMOTE/demo` n'est plus purgé après la bascule : le garder le temps voulu,
  puis le vider à la main.
- Après la bascule, version précédente et version en service sont la même : les images de la
  version d'avant la démonstration sont supprimées du serveur, le retour arrière passe par le
  registre.
- Un retour arrière de la démonstration vers une version antérieure à cet ADR ferait tourner
  des images sans ces garde-fous : ne pas le faire (aucune n'a jamais servi en démonstration).

## Alternatives écartées

- **Deux serveurs** (démo et production) : coût double, et la répétition de la bascule n'aurait
  plus de sens.
- **Même base, chaîne démo seulement** (ADR 0006 sur le serveur) : comptes, avis, notifications et
  ingestion de la démo resteraient dans la base de production.
- **Marquer la base par son nom seul** (`*_demo`) : une sauvegarde restaurée sous un autre nom
  perdrait sa marque ; la ligne `server_role` voyage avec la sauvegarde.
