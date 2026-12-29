"""Bout en bout : le connecteur de production (plan Pro) et le backfill contre le simulateur.

Base PostgreSQL jetable (`TEST_DATABASE_URL`, sinon ignoré), source synthétique.
"""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from mock_api_sports.sample import TEAMS, write_source
from mock_api_sports.server import SimClock, Simulator, State, serve
from mock_api_sports.source import load
from mock_api_sports.world import World
from statpulse_core.models import (
    Absence,
    Fixture,
    FixtureDetail,
    Lineup,
    OddsSnapshot,
    PlayerSeasonStat,
    Team,
    TeamMatchStat,
)
from statpulse_ingest.sync import backfill_plan, snapshot_odds
from statpulse_providers import ApiSportsProvider, Plan
from statpulse_providers.cache import RawPayloadStore
from statpulse_providers.quota import QuotaGuard

NOW = datetime(2025, 6, 1, 12, 0, tzinfo=UTC)
Sessions = async_sessionmaker[AsyncSession]


@pytest_asyncio.fixture
async def env(
    migrated: tuple[AsyncEngine, str], tmp_path: Path
) -> AsyncIterator[tuple[Sessions, ApiSportsProvider, str]]:
    engine, _ = migrated
    sessions = async_sessionmaker(engine)
    async with sessions() as s, s.begin():
        for name in TEAMS.values():
            s.add(Team(internal_key=f"TST:{name}", name=name, country="England"))
    clock = SimClock(NOW, speed=0)
    world = World(load([write_source(tmp_path / "src")]), now=clock.now)
    httpd = serve(Simulator(world, State(per_minute=0), clock), "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    provider = ApiSportsProvider(
        SecretStr("cle-de-test"),
        store=RawPayloadStore(sessions),
        quota=QuotaGuard(sessions, "api_sports", default_limit=100, reserve_fraction=0.05),
        plan=Plan.FREE,  # le plan réel est lu sur /status
        base_url=base,
        media_url=base,
        retry_waits=(0.0, 0.0, 0.0),
    )
    yield sessions, provider, base
    await provider.aclose()
    httpd.shutdown()
    httpd.server_close()


async def _admin(base: str, path: str, body: dict[str, object]) -> None:
    async with httpx.AsyncClient() as client:
        (await client.post(base + path, json=body)).raise_for_status()


async def _count(sessions: Sessions, model: type) -> int:
    async with sessions() as s:
        return int(await s.scalar(select(func.count()).select_from(model)) or 0)


async def test_pro_backfill_runs_end_to_end(
    env: tuple[Sessions, ApiSportsProvider, str],
) -> None:
    sessions, provider, base = env
    status = await provider.refresh_status()
    assert status.plan is Plan.PRO and status.limit_day == 7500

    async def no_sleep(_: float) -> None:
        return None

    info = await backfill_plan(
        sessions, provider, [(39, 2024)], today=date(2025, 6, 1), sleep=no_sleep
    )
    assert info["completed"] == [
        f"39/2024/{s}" for s in ("reference", "fixtures", "details", "injuries", "player_stats")
    ]
    assert await _count(sessions, Fixture) == 12
    async with sessions() as s:
        details = (await s.execute(select(FixtureDetail))).scalars().all()
        assert len(details) == 12 and all(
            d.has_statistics and d.has_lineups and d.has_players for d in details
        )
        sot = (await s.execute(select(TeamMatchStat.shots_on_target))).scalars().all()
        assert len(sot) == 24 and all(v is not None and v >= 0 for v in sot)
    # effectif de 18 : tous sur la feuille de match, sauf l'absent du premier match
    assert await _count(sessions, Lineup) == 12 * 2 * 18 - 1
    assert await _count(sessions, Absence) == 1
    assert await _count(sessions, PlayerSeasonStat) == 4 * 18

    # cotes d'avant-match (CLV interne) : horloge du simulateur la veille du premier match
    await _admin(base, "/__mock/clock", {"now": "2024-08-16T12:00:00+00:00", "speed": 0})
    async with sessions() as s:
        first = await s.scalar(select(Fixture.api_sports_id).order_by(Fixture.kickoff_at).limit(1))
    odds = await snapshot_odds(
        sessions, provider, [int(first or 0)], max_age=timedelta(0), sleep=no_sleep
    )
    assert odds["received"] == 1 and await _count(sessions, OddsSnapshot) == 6

    # coupure réseau : le connecteur réessaie et obtient la réponse
    await _admin(base, "/__mock/faults", {"mode": "drop", "times": 1})
    body = await provider.fetch("/leagues", {"id": 39}, use_cache=False)
    assert body["results"] == 1

    logo = await provider.team_logo(9101)
    assert logo.content_type == "image/png"
