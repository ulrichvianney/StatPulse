# Remplaçants locaux de la répétition

Petits services en bibliothèque standard. Ils tiennent, sur le poste, le rôle de services
externes de la production, pour la répétition générale (phase 6 bis, issues #112, #113 et
#124). **Jamais utilisés en production.**

| Service | Remplace | Rôle |
|---|---|---|
| `github` (port 8090) | API GitHub de la publication des hashes (ADR 0010) | API « contents » écrite dans un vrai dépôt Git local, un commit par jour publié |
| `heartbeat` (port 8091) | Healthchecks.io / UptimeRobot (ADR 0015) | battements, `/fail`, silence au-delà d'un délai : alerte par e-mail (Mailpit) |
| `revenuecat` (port 8092) | SDK et webhooks RevenueCat (achats) | store d'un téléphone de test pour le faux SDK de l'app (variante `development`), webhooks signés vers l'API |

`github` et `heartbeat` tournent dans la pile de répétition (`infra/compose.rehearsal.yml`).
`revenuecat` se lance à part, sur le poste, contre une API locale (`apps/mobile/.maestro/README.md`).

Les deux autres remplaçants sont des images publiques : MinIO pour le stockage S3 des
sauvegardes, Mailpit pour le SMTP. Le simulateur API-Sports est dans `tools/mock-api-sports`.

## Faux GitHub

L'application y pointe par `LEDGER_PUBLISH_API_URL=http://github-standin:8090`, avec un
`LEDGER_PUBLISH_TOKEN` quelconque (exigé, jamais vérifié ni journalisé). Le comportement de
GitHub est imité sur deux points :
- un fichier déjà présent n'est jamais réécrit : sans `sha`, la réponse est 422 ;
- le contenu est rendu en base64, coupé en lignes.

Les dépôts sont créés à la première publication, sous `STANDIN_GITHUB_ROOT/<propriétaire>/<dépôt>`.

```bash
curl -s "localhost:8090/__standin/log?repo=statpulse/statpulse-ledger"   # commits publiés
git -C <dossier>/statpulse/statpulse-ledger log --stat                   # ou directement
```

## Faux service de surveillance

`MONITOR_HEARTBEAT_URL=http://heartbeat-standin:8091/ping/worker` pour le worker, et
`BACKUP_HEARTBEAT_URL=http://heartbeat-standin:8091/ping/backup` pour les sauvegardes. Il
envoie trois sortes d'alertes :
- **silence** : aucun battement depuis plus que le délai du contrôle (worker ou serveur
  arrêtés). Un seul e-mail tant que le silence dure ;
- **échec signalé** : un appel sur `/fail`, avec le message reçu ;
- **rétabli** : le premier battement après une alerte.

Variables :

| Variable | Défaut |
|---|---|
| `HEARTBEAT_SMTP_HOST`, `HEARTBEAT_SMTP_PORT` | `mailpit`, `1025` |
| `HEARTBEAT_ALERT_FROM`, `HEARTBEAT_ALERT_TO` | adresses en `statpulse.localhost` |
| `HEARTBEAT_TIMEOUT` | `900` secondes |
| `HEARTBEAT_TIMEOUTS` | délais par contrôle, ex. `worker=120,backup=90000` |

`GET /checks` donne l'état des contrôles.

## Image et tests

```bash
docker build -f tools/rehearsal-standins/Dockerfile -t statpulse-rehearsal-standins .
docker run --rm statpulse-rehearsal-standins github      # ou heartbeat (défaut)
uv run pytest tools/rehearsal-standins
```

Les tests font tourner les clients de production contre ces services :
`GitHubLedgerPublisher` (création, idempotence, conflit, commit Git) et
`statpulse_providers.heartbeat.ping` (silence, échec, rétablissement).

## Faux RevenueCat

```bash
PYTHONPATH=tools/rehearsal-standins \
REVENUECAT_STANDIN_WEBHOOK_URL=http://127.0.0.1:8010/v1/webhooks/revenuecat \
REVENUECAT_STANDIN_AUTH="Bearer <valeur de test, la même que REVENUECAT_WEBHOOK_SECRET de l'API>" \
uv run python -m rehearsal_standins revenuecat
```

Il écoute sur `127.0.0.1` par défaut : il envoie des webhooks authentifiés pour n'importe quel
compte, il ne doit pas être joignable depuis le réseau. Environnement des événements :
`REVENUECAT_STANDIN_ENVIRONMENT` (défaut `SANDBOX`, ignoré par une API en `APP_ENV=production`).

- Pour l'app : `/v1/offerings` (hebdomadaire, mensuelle, annuelle), `/v1/purchase`, `/v1/restore`.
- Pour les tests : `POST /__standin/next` (`{"outcome": "cancelled" | "pending" | "error"}`,
  issue du prochain achat), `/__standin/<cancel|uncancel|renew|billing-issue|expire|refund>`
  (actions du store), `/__standin/reset`, et `GET /__standin/state` (webhooks livrés, sans
  l'en-tête d'authentification).

Comme RevenueCat : un achat sur le même store par un autre compte transfère d'abord l'abonnement
(`TRANSFER`), un changement de formule porte l'ancien produit dans `product_id` et le nouveau
dans `new_product_id`, un abonnement expiré n'envoie plus rien. Le scénario
`infra/rehearsal/scenarios/achats-webhooks.cjs` ne s'en sert pas : il envoie ses webhooks
lui-même à la pile de production de la répétition.
