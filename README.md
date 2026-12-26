# StatPulse

Analyse statistique de football : probabilités 1N2, Over/Under 2,5, BTTS, score le
plus probable et facteurs explicatifs, avec un track record public et vérifiable.

StatPulse est une application d'**analyse**, pas de paris : aucun lien, logo ou
publicité de bookmaker, aucune promesse de gains.

Périmètre initial : Premier League, Liga, Serie A, Bundesliga, Ligue 1, Ligue des
champions, Ligue Europa.

## Structure

```
apps/mobile            Expo (React Native, TypeScript, Expo Router)
apps/web               Next.js : landing, track record public, back-office
services/api           FastAPI
services/worker        Celery + Celery Beat
packages/py/core       modèles SQLAlchemy, settings, référentiel
packages/py/engine     moteur de prédiction
packages/py/providers  connecteurs fournisseurs de données, cache brut, quotas
packages/ts/api-client client TypeScript généré depuis l'OpenAPI de l'API
packages/ts/ui-tokens  couleurs, typo, espacements partagés
research/              prototype et backtests (jamais importé par la production)
infra/                 docker-compose, Dockerfiles
docs/adr/              décisions d'architecture
```

## Prérequis

- Node.js 22+ et pnpm
- uv (Python 3.12 géré par uv)
- Docker (PostgreSQL, Redis, API, worker)

## Démarrage

```bash
cp .env.example .env          # puis renseigner les valeurs
pnpm install
uv sync
docker compose --env-file .env -f infra/docker-compose.yml up -d
uv run alembic upgrade head   # crée feature_flags et job_runs
curl localhost:8000/health
```

## Commandes

| Commande | Rôle |
| --- | --- |
| `pnpm lint` · `pnpm typecheck` · `pnpm test` | vérifications TypeScript |
| `uv run ruff check .` | lint Python |
| `uv run mypy packages services` | types Python |
| `uv run pytest` | tests Python (ceux qui touchent PostgreSQL exigent `TEST_DATABASE_URL`, sinon ils sont ignorés) |
| `pnpm gen:api` | régénère le client TypeScript depuis l'OpenAPI |
| `uv run uvicorn statpulse_api.main:app --reload` | lance l'API (`/health`, `/v1/...`, doc sur `/docs`) |
| `uv run statpulse seed teams` | clubs et alias initiaux (idempotent) |
| `uv run statpulse seed team-aliases` | ids API-Sports des 165 clubs (`data/seeds/`), résout les non-rapprochés |
| `uv run statpulse provider status` | plan API-Sports détecté et quota du jour |
| `uv run statpulse ingest backfill -c 39 -s 2024` | ingestion d'une compétition-saison (reprend si interrompu) |
| `uv run statpulse predict --fixture <id> --as-of 2025-01-12` | pronostic d'un match (`--publish` : journal immuable) |
| `uv run statpulse ledger verify` | recalcule les chaînes de hashes (production et démo) |
| `uv run statpulse ingest backfill --all` | backfill des 7 compétitions, saisons 2024 à 2022 (à relancer chaque jour) |
| `uv run statpulse demo start --date 2025-01-15` · `demo advance --days 1` · `demo status` · `demo reset --yes` | mode démo : matchs passés rejoués sur une chaîne séparée |
| `uv run statpulse data-report` | couverture par compétition-saison |
| `uv run statpulse unmatched list` · `adopt <id>` · `map <id> <clé>` | équipes non rapprochées |

Les règles du projet sont décrites dans [CLAUDE.md](CLAUDE.md).
