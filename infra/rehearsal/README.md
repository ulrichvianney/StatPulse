# Répétition générale locale

La production complète tourne sur le poste de développement, sans rien acheter ni déployer
(phase 6 bis). Les sept scénarios de la répétition et leurs sorties sont dans
`docs/exploitation/repetition.md`.

## Ce qui est réel, ce qui est remplacé

| Production | Répétition |
| --- | --- |
| VPS Ubuntu 24.04 | conteneur `vps` (Ubuntu 24.04, systemd, sshd), préparé par `infra/server/bootstrap.sh` tel quel |
| `compose.prod.yml`, `Caddyfile`, `infra/server/*.sh` | identiques, déposés par la commande imposée `ssh-gate.sh` |
| Images construites par la CI, tirées de ghcr.io | mêmes Dockerfiles et mêmes options de build, chargées dans le Docker du VPS (ghcr.io injoignable : `deploy.sh` prend les images locales) |
| Let's Encrypt | autorité locale de Caddy pour `*.localhost`, racine créée par `rehearsal.sh bootstrap` |
| API-Sports (plan Pro) | `tools/mock-api-sports` |
| Dépôt GitHub public des hashes | `tools/rehearsal-standins` (`github`) : un vrai dépôt Git local |
| Healthchecks.io / UptimeRobot | `tools/rehearsal-standins` (`heartbeat`) : alertes envoyées à Mailpit |
| SMTP (Brevo, Resend…) | Mailpit |
| Stockage S3 des sauvegardes | MinIO |

Seules quatre variables du `.env` sont propres à la répétition : `API_SPORTS_BASE_URL`,
`API_SPORTS_MEDIA_URL` et `LEDGER_PUBLISH_API_URL`, qui pointent vers les remplaçants, et
`STATPULSE_REHEARSAL=true`, sans laquelle l'application refuse ces hôtes remplacés en
production. Les adresses des
remplaçants sont des IP fixes (`10.89.0.0/24`) : les conteneurs qui tournent dans le Docker du
VPS ne résolvent pas les noms du réseau de la répétition.

## Utilisation

Depuis la racine du dépôt, dans Git Bash (Windows) ou sous Linux, avec Docker démarré :

```bash
infra/rehearsal/rehearsal.sh up                     # remplaçants et VPS
infra/rehearsal/rehearsal.sh bootstrap              # bootstrap.sh, puis .env et backup.env
infra/rehearsal/rehearsal.sh images v0.1.0-rehearsal.1
infra/rehearsal/rehearsal.sh deploy v0.1.0-rehearsal.1
infra/rehearsal/rehearsal.sh vps server/compose.sh exec api statpulse ledger verify
infra/rehearsal/rehearsal.sh status                 # adresses utiles
infra/rehearsal/rehearsal.sh down                   # arrêt, données gardées
infra/rehearsal/rehearsal.sh reset --yes            # tout effacer (clés gardées)
```

Avec les réponses réelles du plan gratuit (jamais dans le dépôt), au moment de `up` :

```bash
MOCK_API_SPORTS_SOURCE_DIR="C:/Users/<vous>/Downloads/Pronostic/api_cache" infra/rehearsal/rehearsal.sh up
```

Heure de production pilotée (`STATPULSE_REHEARSAL_CLOCK`) : le worker, la CLI et le
simulateur passent à l'heure donnée et avancent à la vitesse choisie (1 à 60) ; l'API ne décale
que l'heure de l'application (comptes et jetons à l'heure réelle). L'heure pilotée ne recule
jamais. Les tâches planifiées demandent `STATPULSE_BEAT_ENABLED=true` dans le `.env` du VPS.

```bash
infra/rehearsal/rehearsal.sh clock 2027-01-01T17:50:00Z 60   # une minute réelle = une heure
infra/rehearsal/rehearsal.sh clock 2027-01-03T12:00:00Z 1    # retour à la vitesse réelle
infra/rehearsal/rehearsal.sh clock real                       # heure réelle, si l'heure pilotée n'est pas en avance
```

L'heure pilotée est gardée dans le `.env` du VPS ; celle du simulateur n'est qu'en mémoire :
`down`, `up` ou un redémarrage de Docker la remettent à l'heure réelle, et `up` la réaligne
alors sur le VPS. `clock` règle le VPS d'abord, attend qu'api et worker soient sains, puis le
simulateur, et refuse toute heure antérieure à la plus avancée des deux horloges. Interrompu
(Ctrl-C) pendant le changement, il laisse api et worker arrêtés : relancer `clock`, ou
`rehearsal.sh vps server/compose.sh up -d api worker`.

Mode du serveur (ADR 0020) : `bootstrap` écrit `STATPULSE_SERVER_MODE=production` dans le `.env`
du VPS, ou `demo` avec `STATPULSE_REHEARSAL_SERVER_MODE=demo` (pile remise à zéro avant). En
démonstration, `clock` est refusé : la démo a sa propre horloge (`statpulse demo start|advance`).
La bascule se répète par `rehearsal.sh vps server/switch-to-production.sh` (section 10 de
`docs/exploitation/repetition.md`).

Secrets, clés SSH et clés age privées : `STATPULSE_REHEARSAL_HOME` (par défaut
`~/.statpulse-rehearsal`). Le script refuse un dossier situé dans le dépôt. Les secrets de
l'application (`.env`) sont tirés dans le VPS, comme sur le serveur.

Adresses : <https://statpulse.localhost>, <https://api.statpulse.localhost/health>, Mailpit
<http://127.0.0.1:8025>, console MinIO <http://127.0.0.1:9001>. Pour un navigateur, la racine
de l'autorité locale est dans `$STATPULSE_REHEARSAL_HOME/caddy-root.crt`. Avec Playwright, un
profil temporaire et `ignoreHTTPSErrors` suffisent.

Appareil Android (émulateur, ou téléphone en USB) : il ne connaît ni ces noms ni l'autorité
locale. `node infra/rehearsal/api-relay.cjs` relaie l'API en HTTP sur `127.0.0.1:8096`, que
l'appareil joint par `adb reverse tcp:8096 tcp:8096` ; le client de développement y pointe avec
`EXPO_PUBLIC_API_URL=http://localhost:8096` (seule la variante development accepte le HTTP).
C'est ainsi que se font les captures des stores (`apps/mobile/.maestro/captures/run.sh`). Pour
un téléphone hors USB (APK preview, en HTTPS), le relais est exposé le temps d'un essai par un
tunnel ngrok : `docs/exploitation/repetition.md`, section 9.

## Écarts connus avec la production

- `bootstrap.sh` tourne sans terminal : le compte `deploy` n'a pas de mot de passe sudo, et
  les commandes d'administration passent par `rehearsal.sh root`. Pas de fichier d'échange
  (`SWAP_SIZE=0`) ni de redémarrage automatique.
- L'étape `login` du workflow (jeton ghcr.io) est sautée : le registre n'est pas joignable.
- Le compte MinIO est celui d'administration ; en production, la clé d'accès S3 n'a pas le
  droit de créer de bucket.
- Les remplaçants sont joints en HTTP et en SMTP sans TLS ni authentification
  (`SMTP_STARTTLS=false`). En production, tout passe en HTTPS et le SMTP utilise STARTTLS.
- Les clés age sont tirées dans un conteneur jetable sans réseau (`alpine` + `age`), hors du
  VPS. En production, l'exploitant les tire sur son poste.
- Le conteneur `vps` est privilégié, ce qu'exigent systemd et Docker. Il a donc accès au noyau
  de la machine virtuelle de Docker Desktop. Rien ne limite sa mémoire ni son processeur : les
  ressources sont celles de Docker Desktop, pas celles de l'offre de VPS visée.

## Contrôle de `bootstrap.sh` (CI)

`infra/rehearsal/bootstrap-check.sh` joue `infra/server/bootstrap.sh` à blanc dans un conteneur
Ubuntu 24.04 avec systemd (l'image du VPS de la répétition), deux fois de suite. Il échoue si
un passage échoue, si le second affiche un avertissement (hors celui, attendu sans terminal,
du mot de passe de `deploy`), si le second modifie un fichier que le script écrit (contenu,
droits, propriétaire), ou si SSH, Docker, fail2ban, les mises à jour automatiques, le minuteur
de sauvegarde ou UFW ne sont pas actifs. La CI le lance à chaque PR (job `bootstrap`) ; sur le
poste, Docker démarré : `infra/rehearsal/bootstrap-check.sh` (une dizaine de minutes). Le
conteneur et ses volumes sont supprimés à la fin, même en cas d'échec.
L'image `statpulse-bootstrap-check:dev` est gardée (cache de construction). Non couverts, faute
de pouvoir le faire dans un conteneur : le fichier d'échange (`SWAP_SIZE`), le redémarrage
automatique et la saisie du mot de passe de `deploy`.
