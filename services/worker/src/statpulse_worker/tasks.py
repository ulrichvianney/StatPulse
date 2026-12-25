"""Tâches Celery. Chaque tâche d'ingestion écrit dans `job_runs` (voir statpulse_ingest)."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core.db import create_engine, create_session_factory
from statpulse_core.settings import get_settings
from statpulse_ingest import sync
from statpulse_providers import ApiSportsProvider, build_api_sports
from statpulse_worker.app import app


@asynccontextmanager
async def runtime() -> AsyncIterator[tuple[async_sessionmaker[AsyncSession], ApiSportsProvider]]:
    """Sessions et fournisseur construits depuis la configuration (clé côté serveur seulement)."""
    engine = create_engine()
    sessions = create_session_factory(engine)
    provider = build_api_sports(get_settings(), sessions)
    try:
        yield sessions, provider
    finally:
        await provider.aclose()
        await engine.dispose()


def run[T](job: Callable[[async_sessionmaker[AsyncSession], ApiSportsProvider], Awaitable[T]]) -> T:
    async def main() -> T:
        async with runtime() as (sessions, provider):
            return await job(sessions, provider)

    return asyncio.run(main())


@app.task(name="statpulse.ping")
def ping() -> str:
    return "pong"


@app.task(name="statpulse.sync_reference")
def sync_reference(competition: int, season: int) -> dict[str, Any]:
    return run(lambda s, p: sync.sync_reference(s, p, competition, season))


@app.task(name="statpulse.sync_fixtures")
def sync_fixtures(competition: int, season: int) -> dict[str, Any]:
    return run(lambda s, p: sync.sync_fixtures(s, p, competition, season))


@app.task(name="statpulse.sync_fixtures_by_date")
def sync_fixtures_by_date(day: str) -> dict[str, Any]:
    """`day` au format AAAA-MM-JJ (jour UTC)."""
    return run(lambda s, p: sync.sync_fixtures_by_date(s, p, date.fromisoformat(day)))


@app.task(name="statpulse.sync_injuries")
def sync_injuries(competition: int, season: int) -> dict[str, Any]:
    return run(lambda s, p: sync.sync_injuries(s, p, competition, season))


@app.task(name="statpulse.sync_player_stats")
def sync_player_stats(competition: int, season: int) -> dict[str, Any]:
    return run(lambda s, p: sync.sync_player_stats(s, p, competition, season))


@app.task(name="statpulse.backfill")
def backfill(competitions: list[int], seasons: list[int]) -> dict[str, Any]:
    return run(lambda s, p: sync.backfill(s, p, competitions, seasons))
