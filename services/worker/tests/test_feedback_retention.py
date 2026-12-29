"""Conservation des avis de l'app (#100, ADR 0017) : purge après N mois, capture comprise.

Avis et comptes synthétiques ; la purge suit l'horloge de l'application (ici simulée, figée).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from statpulse_core import clock
from statpulse_core.models import Feedback, JobRun, User
from statpulse_core.settings import Settings
from statpulse_worker import scheduled

T0 = datetime(2027, 3, 31, 2, 30, tzinfo=UTC)
SIM = datetime(2026, 3, 31, 2, 30, tzinfo=UTC)  # heure simulée, passée (bornée par l'heure réelle)


def test_months_before_keeps_day_and_time_or_takes_the_last_day() -> None:
    assert scheduled.months_before(T0, 12) == datetime(2026, 3, 31, 2, 30, tzinfo=UTC)
    assert scheduled.months_before(T0, 1) == datetime(2027, 2, 28, 2, 30, tzinfo=UTC)
    assert scheduled.months_before(datetime(2028, 3, 31, tzinfo=UTC), 1).day == 29  # bissextile
    assert scheduled.months_before(T0, 15) == datetime(2025, 12, 31, 2, 30, tzinfo=UTC)


def test_retention_is_configurable_and_bounded() -> None:
    def settings(**values: Any) -> Settings:
        return Settings(_env_file=None, database_url=None, **values)  # type: ignore[call-arg]

    assert settings().feedback_retention_months == 12
    assert settings(feedback_retention_months=6).feedback_retention_months == 6
    for bad in (0, -1, 121):
        with pytest.raises(ValidationError):
            settings(feedback_retention_months=bad)


async def test_purge_follows_the_clock_and_deletes_screenshots(
    migrated: tuple[AsyncEngine, str],
) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session, session.begin():
        user = User(email="avis@example.org", country="SN", adult_confirmed_at=SIM)
        session.add(user)
        await session.flush()
        old = datetime(2025, 3, 30, tzinfo=UTC)  # 12 mois et 1 jour avant SIM
        recent = datetime(2025, 4, 1, tzinfo=UTC)
        session.add_all(
            [
                Feedback(
                    user_id=user.id,
                    message="Ancien avis synthétique",
                    app_version="1.0.0",
                    platform="android",
                    screenshot=b"\xff\xd8synthetique",
                    screenshot_consent_at=old,
                    created_at=old,
                ),
                Feedback(
                    user_id=user.id,
                    message="Avis récent synthétique",
                    app_version="1.0.0",
                    platform="ios",
                    created_at=recent,
                ),
            ]
        )

    async def remaining() -> list[str]:
        async with sessions() as session:
            return list(await session.scalars(select(Feedback.message)))

    try:
        clock.set_clock(clock.DemoClock(sim_anchor=SIM, real_anchor=clock.real_now()))
        first = await scheduled.purge_feedback(sessions, months=12)
        assert first["deleted"] == 1 and first["before"] == "2025-03-31T02:30:00+00:00"
        assert await remaining() == ["Avis récent synthétique"]
        async with sessions() as session:  # la capture partait avec la ligne
            assert (
                await session.scalar(select(func.count()).where(Feedback.screenshot.is_not(None)))
                == 0
            )
        assert (await scheduled.purge_feedback(sessions, months=12))["deleted"] == 0  # idempotente

        later = datetime(2026, 4, 2, tzinfo=UTC)
        clock.set_clock(clock.DemoClock(sim_anchor=later, real_anchor=clock.real_now()))
        assert (await scheduled.purge_feedback(sessions, months=12))["deleted"] == 1
        assert await remaining() == []
    finally:
        clock.set_clock(clock.SystemClock())

    async with sessions() as session:
        runs = await session.scalar(
            select(func.count()).select_from(JobRun).where(JobRun.job_name == "purge_feedback")
        )
        assert runs == 3
        assert await session.get(User, user.id) is not None  # le compte, lui, reste


async def test_a_demo_clock_in_the_future_never_purges_early(
    migrated: tuple[AsyncEngine, str],
) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    yesterday = clock.real_now() - timedelta(days=1)
    async with sessions() as session, session.begin():
        user = User(email="futur@example.org", country="CI", adult_confirmed_at=yesterday)
        session.add(user)
        await session.flush()
        session.add(
            Feedback(
                user_id=user.id,
                message="Avis d'hier, synthétique",
                app_version="1.0.0",
                platform="android",
                created_at=yesterday,
            )
        )
    future = clock.real_now() + timedelta(days=5 * 365)
    try:
        clock.set_clock(clock.DemoClock(sim_anchor=future, real_anchor=clock.real_now()))
        assert (await scheduled.purge_feedback(sessions, months=1))["deleted"] == 0
    finally:
        clock.set_clock(clock.SystemClock())
