# CLAUDE.md — règles du projet (mono-repo pronostics football)

Ce fichier est lu par Claude Code à chaque session. Il décrit ce qu'est le projet et
les règles à respecter. Le document de référence complet est « Application de
pronostics sportifs — Analyse experte et cahier des charges v2 » (onglets Analyse,
Prototype football — résultats, Plan de développement).

## Le produit

Application mobile (iOS + Android) d'analyse statistique de matchs de football :
probabilités 1N2, Over/Under 2,5, BTTS, score le plus probable, facteurs explicatifs
(forme, absences, contexte), track record public et vérifiable. Modèle freemium avec
abonnement VIP. Périmètre initial : Premier League, Liga, Serie A, Bundesliga,
Ligue 1, Ligue des champions, Ligue Europa.

C'est une app d'ANALYSE et d'EXPLICATION, pas de paris. Décision du 25/12/2026,
fondée sur les backtests : sur ces 7 compétitions, le modèle ne bat pas les cotes des
bookmakers (combiné aux cotes d'ouverture, il reçoit un poids de 0 %). La valeur du
produit est donc d'expliquer chaque match de façon claire, vérifiable et honnête :
probabilités bien calibrées, facteurs (forme, absences pondérées, calendrier), track
record public. Ne jamais écrire dans l'app, les fiches stores ou le marketing que
l'app « bat les bookmakers », « trouve des paris gagnants » ou garantit des gains.

Ne jamais ajouter : lien, logo, code promo ou publicité de bookmaker ; bouton
« Parier » ; promesse de gains. Le module « value bets » peut exister dans le code
mais reste désactivé par feature flag (`value_bets_enabled = false`, par pays et par
plateforme) ; il ne sera activé que pour une compétition où un backtest aura montré
un CLV positif sur au moins 500 sélections.

## Structure

```
apps/mobile            Expo (React Native, TypeScript, Expo Router)
apps/web               Next.js : landing, track record public, back-office
services/api           FastAPI
services/worker        Celery + Celery Beat
packages/py/core       modèles SQLAlchemy, settings, référentiel
packages/py/engine     moteur de prédiction (Dixon-Coles, Elo, combinaison, absences)
packages/py/providers  connecteurs API-Sports / football-data, cache brut, quotas
packages/ts/api-client client TypeScript GÉNÉRÉ depuis l'OpenAPI de services/api
packages/ts/ui-tokens  couleurs, typo, espacements partagés
research/              prototype et backtests (jamais importé par la production)
infra/                 docker-compose, Dockerfiles, Caddy
docs/adr/              décisions d'architecture (une par fichier)
```

Front (web et mobile) : React, **Tailwind CSS 4** pour tous les styles (via Uniwind sur
mobile), **Zustand** pour l'état client partagé. Pas de CSS écrit à la main, de CSS
Modules, de `StyleSheet` ni de `style={{…}}` ; les seuls fichiers CSS sont les points
d'entrée Tailwind et le thème partagé `packages/ts/ui-tokens/theme.css`. Exception : les
API qui n'acceptent qu'une couleur (options de navigation, `ActivityIndicator`) utilisent
les tokens TypeScript. Voir `docs/adr/0002-tailwind-uniwind-zustand.md`.

Outils : pnpm + Turborepo (TypeScript), uv workspace (Python 3.12).

## Commandes

- `docker compose --env-file .env -f infra/docker-compose.yml up -d` : PostgreSQL, Redis,
  API, worker (`--env-file .env` est nécessaire : Compose ne lit sinon que `infra/.env`)
- `uv run alembic upgrade head` : applique les migrations (`alembic.ini` à la racine,
  `DATABASE_URL` dans `.env`)
- `pnpm lint` · `pnpm typecheck` · `pnpm test`
- `uv run ruff check .` · `uv run mypy packages services tools` · `uv run pytest`
- `pnpm gen:api` : régénère `packages/ts/api-client` depuis l'OpenAPI de l'API
- `uv run uvicorn statpulse_api.main:app --reload` : API publique `/v1` (enveloppe `meta.mode`,
  cache Redis, limite de débit, voir `docs/adr/0007-api-publique-v1.md`)
- `uv run statpulse ingest backfill -c 39 -s 2024` · `uv run statpulse data-report [--details]` :
  ingestion et contrôle qualité des données (`seed teams`, `seed team-aliases`,
  `provider status` qui lit le plan réel via `/status`, `unmatched list|adopt|adopt-all|map`,
  `adopt-all` n'écrivant rien sans `--yes`) ; les tests qui touchent PostgreSQL exigent
  `TEST_DATABASE_URL`, sinon ils sont ignorés
- `uv run statpulse predict --fixture <id> [--as-of 2025-01-12] [--publish]` ·
  `uv run statpulse ledger verify` : pronostic d'un match (probabilités, score probable,
  explications, `data_quality`), publication dans le journal immuable et vérification de la
  chaîne de hashes (`ledger cancel|seal`, voir `docs/adr/0004-journal-immuable-et-moteur.md`)
- `uv run statpulse ledger publish [--dry-run]` : publie les jours scellés de production dans le
  dépôt public (`LEDGER_PUBLISH_*`, jamais réécrit, voir `docs/adr/0010-publication-externe-des-hashes.md`)
- `uv run statpulse admin create --email <adresse> --role admin` : crée un compte du back-office
  (mot de passe demandé, enrôlement TOTP obligatoire ; `admin list|disable|enable|role|unlock|reset-totp|password`,
  `ADMIN_SECRET_KEY` requis, voir `docs/adr/0013-back-office.md`) ; le back-office est servi par
  `apps/web` sous `/admin` et ne passe que par `/v1/admin/*`
- `pnpm --filter @statpulse/web test:e2e` : Playwright (site public, back-office, script de vérification)
  sur une base JETABLE préparée par `services/api/scripts/e2e_seed.py --out <comptes.json>`
  (`E2E_ACCOUNTS`) ; headless en CI, `--headed` en local (actions ralenties, `E2E_SLOWMO`)
- `uv run statpulse ingest backfill --all` : backfill des 7 compétitions, reprenable (plan gratuit :
  saisons 2024 à 2022 ; plan Pro : de la saison en cours à 2015, avec le détail des matchs, voir
  `docs/adr/0016-plan-pro-detail-des-matchs.md`)
- `uv run python -m mock_api_sports serve` (depuis `tools/mock-api-sports`) : faux API-Sports en
  plan Pro pour la répétition locale, qui rejoue les réponses du plan gratuit lues hors du dépôt
  (`MOCK_API_SPORTS_SOURCE`) et complète le reste par des données synthétiques déterministes ;
  l'application y pointe par `API_SPORTS_BASE_URL` et `API_SPORTS_MEDIA_URL`, jamais en production
  (`tools/mock-api-sports/README.md`)
- `infra/rehearsal/rehearsal.sh up|bootstrap|images vX.Y.Z|deploy vX.Y.Z|vps <cmd>|root <cmd>|clock <heure> [vitesse]|status|down|reset --yes`
  (Git Bash) : répétition générale locale (`infra/compose.rehearsal.yml`). Un « VPS » Ubuntu 24.04
  est préparé par `bootstrap.sh`, puis la production y est déployée par SSH comme la CI.
  Remplaçants : Mailpit, MinIO, simulateur, faux GitHub, battements de cœur ; `clock` pilote l'heure
  de production (worker, CLI, simulateur). Secrets hors du dépôt
  (`STATPULSE_REHEARSAL_HOME`) ; voir `infra/rehearsal/README.md` et `docs/exploitation/repetition.md`
- `pnpm store:prereview [--apk <fichier>] [--site https://…] [--captures <dossier>] [--out <dossier>]` :
  pré-revue des stores (textes, obligations, paywall, build Android, configuration iOS de
  production, questionnaires comparés au code, site, captures), rapport hors du dépôt
  (`docs/stores/README.md`) ; captures par `apps/mobile/.maestro/captures/run.sh`
- `uv run statpulse backtest [--from 2023-07-01 --to 2026-06-30] [--json]` : backtest
  d'acceptation, le moteur de production rejoué chaque lundi sur la base (lecture seule) et
  comparé à `data/reference/backtest_reference.json` (`research/acceptation-plan-pro/`)
- `uv run celery -A statpulse_worker.app:app worker -B` : worker et Beat ; tâches planifiées (nuit,
  J-1, H-45, règlement, scellement, notifications ; rattrapage au démarrage ; avec le plan Pro,
  détail des matchs la nuit, compositions avant H-45, cotes pour le CLV interne) actives
  seulement si `STATPULSE_BEAT_ENABLED=true`
  (`docs/adr/0009-worker-planifie.md`, `docs/adr/0016-plan-pro-detail-des-matchs.md`)
- `uv run statpulse demo start --date 2025-01-15` · `demo advance --days 3` · `demo status` ·
  `demo reset --yes` : mode démo (horloge simulée, chaîne de journal séparée dans le schéma
  `demo`, voir `docs/adr/0006-mode-demo.md`) ; le code lit l'heure via `statpulse_core.clock`,
  jamais `datetime.now()`, sauf ingestion et quota fournisseur (heure réelle)
- Production : `infra/compose.prod.yml` et `infra/server/` (durcissement `bootstrap.sh`,
  `deploy.sh`, sauvegardes chiffrées `backup.sh` / `restore.sh`), déploiement par tag `v*` sur
  `main` (`.github/workflows/deploy.yml`), mode choisi par `STATPULSE_SERVER_MODE` du `.env`
  (`production`, démo refusée ; ou `demo` sur sa propre base, puis bascule par
  `server/switch-to-production.sh` ; rôle de la base `statpulse server claim|status`, voir
  `docs/adr/0020-demonstration-sur-le-serveur.md`),
  surveillance `statpulse.watchdog` (`docs/adr/0015-production-sur-un-vps.md`, procédure
  `docs/exploitation/production.md`). Aucune commande sur le serveur depuis l'agent : scripts
  et procédures seulement. Sans Docker en local, images et sauvegarde/restauration sont
  vérifiées par la CI

Avant de dire qu'une tâche est terminée : lint, types et tests passent sur ce qui a
été modifié.

## Branches et workflow Git

- `develop` est la branche principale (par défaut sur GitHub) : toute PR la cible.
- `main` ne reçoit que les releases (merge de `develop` à chaque version).
- Jamais de commit direct sur `develop` ni sur `main` : une branche `feature/...` par
  sujet, puis une PR vers `develop`. Commits petits, messages en français.
- Chaque itération a son milestone et ses issues GitHub ; la PR les référence
  (`Closes #n` seulement si tous les critères de l'issue sont vérifiés, sinon `Refs #n`).

## Règles non négociables

1. **Secrets** : jamais dans le repo, ni dans les logs, ni dans l'app mobile.
   `.env.example` liste les variables sans valeur. La clé API-Sports
   (`API_SPORTS_KEY`) n'existe que côté serveur.
2. **Point-in-time** : une prédiction ne peut utiliser que des données disponibles
   avant son horodatage. Toute nouvelle variable du moteur doit le prouver par un test.
3. **Journal immuable** : `prediction_ledger` est en ajout seul (trigger PostgreSQL
   qui refuse UPDATE/DELETE), chaque ligne contient le hash de la précédente. Ne
   jamais contourner ce mécanisme, même pour une correction : on ajoute une ligne
   d'annulation motivée.
4. **Droits VIP vérifiés côté serveur uniquement.** L'app n'est jamais une source de
   vérité pour l'abonnement ; RevenueCat (webhooks signés) l'est.
5. **Quota fournisseur** : tout appel externe passe par `packages/py/providers`, qui
   met en cache la réponse brute (`raw_payloads`) et refuse d'appeler sous la
   réserve de quota. Une réponse en erreur n'est jamais mise en cache.
6. **Le moteur ne change pas sans backtest** : toute modification de
   `packages/py/engine` doit passer le test de non-régression (matchs de référence
   figés, tolérance 1e-6) ou être accompagnée d'un nouveau backtest documenté dans
   `research/` montrant qu'elle ne dégrade ni la log loss ni la calibration.
7. **Client API généré** : ne jamais écrire à la main de types qui existent dans
   l'OpenAPI ; régénérer avec `pnpm gen:api`.
8. **Dates** : tout est stocké en UTC ; l'affichage se fait dans le fuseau de
   l'utilisateur.
9. **Langue** : interface en français et en anglais dès le départ (i18n), code et
   noms techniques en anglais, documentation projet en français.
10. **Navigateur et écran** : ne jamais lancer de navigateur avec le profil de
    l'utilisateur (Edge, Chrome) ni prendre de capture de son écran. Pour tester une app
    web : Playwright en mode headless avec un profil temporaire isolé, et capture de la
    seule page testée (pour le mobile : capture de l'émulateur via `adb`, pas du bureau).
11. **Données fournisseur** : aucune réponse réelle d'API-Sports ou de football-data dans
    le repo (ni `api_cache/`, ni `raw/`, ni CSV de matchs). Tests sur fixtures
    synthétiques. Seule exception : `data/seeds/`, pour des tables de correspondance
    d'identifiants.

## Chiffres de référence du prototype (backtest 2023-24 à 2025-26)

Log loss 1N2 sur 5 256 matchs de championnat : modèle C (Dixon-Coles buts + tirs
cadrés combiné à Elo, recalibré) 0,9815 ; Elo 0,9862 ; fréquences 1,0756 ;
marché à la clôture 0,9637. Calibration : 0,5 point d'écart. CLV des value bets :
−4,2 % (d'où le module désactivé). Paramètres : demi-vie 200 jours, alpha 1e-3,
poids des tirs cadrés 0,5 ; combinaison poids B 0,576, température 0,920.

Couche absences (API-Sports, 2024-25, 2 071 matchs) : absences comptées ou pondérées
par l'importance des joueurs en saison N-1 (temps de jeu, buts + passes, poste) :
0,9786 → 0,9782, gain non significatif. On la garde pour les EXPLICATIONS (l'effet
va dans le bon sens), pas comme source de précision. Code : `research/prototype-football/`
(`player_weights.py`, `exp_weighted.py`).
