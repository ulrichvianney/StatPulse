"""Synchronisation de nuit : logos des équipes en dernier, seulement si le drapeau est activé,
jamais un échec de la tâche."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core.models import FeatureFlag
from statpulse_ingest import logos, sync
from statpulse_providers import Plan, PlanLimitError
from statpulse_worker import scheduled

NIGHT = datetime(2026, 12, 27, 3, tzinfo=UTC)


class Provider:
    plan = Plan.FREE


async def _enable(engine: AsyncEngine) -> None:
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(FeatureFlag).where(FeatureFlag.key == logos.TEAM_LOGOS_FLAG).values(enabled=True)
        )


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []

    async def ok(*args: Any, **kwargs: Any) -> dict[str, Any]:
        seen.append("provider")
        return {}

    monkeypatch.setattr(sync, "sync_fixtures_by_date", ok)
    monkeypatch.setattr(sync, "sync_injuries", ok)
    monkeypatch.setattr(sync, "sync_fixture_details", ok)
    monkeypatch.setattr(sync, "sync_player_stats", ok)
    return seen


async def test_logos_step_waits_for_the_flag(
    migrated: tuple[AsyncEngine, str], monkeypatch: pytest.MonkeyPatch, calls: list[str]
) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    received: list[dict[str, Any]] = []

    async def fake_sync(sessions: Any, provider: Any, **kwargs: Any) -> logos.LogoRun:
        calls.append("logos")
        received.append(kwargs)
        return logos.LogoRun(stored=2, missing=[9])

    monkeypatch.setattr(logos, "sync_team_logos", fake_sync)
    done = await scheduled.night_sync(sessions, Provider(), now=NIGHT)  # type: ignore[arg-type]
    assert done["logos_status"] == "disabled" and "logos" not in calls

    await _enable(engine)
    calls.clear()
    done = await scheduled.night_sync(sessions, Provider(), now=NIGHT)  # type: ignore[arg-type]
    assert calls[-1] == "logos"  # en dernier, même en plan gratuit
    assert received == [{"now": NIGHT, "days": 7, "limit": 60}]
    assert done["logos_status"] == "ok"
    assert done["logos"] == {"stored": 2, "missing": 1}


async def test_logos_never_fail_the_night(
    migrated: tuple[AsyncEngine, str], monkeypatch: pytest.MonkeyPatch, calls: list[str]
) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    await _enable(engine)

    async def stopped(*args: Any, **kwargs: Any) -> logos.LogoRun:
        return logos.LogoRun(stored=1, stopped="rate_limited")

    monkeypatch.setattr(logos, "sync_team_logos", stopped)
    done = await scheduled.night_sync(sessions, Provider(), now=NIGHT)  # type: ignore[arg-type]
    assert done["logos_status"] == "rate_limited" and done.get("status") != "failed"

    async def broken(*args: Any, **kwargs: Any) -> logos.LogoRun:
        raise RuntimeError("base indisponible")

    monkeypatch.setattr(logos, "sync_team_logos", broken)
    done = await scheduled.night_sync(sessions, Provider(), now=NIGHT)  # type: ignore[arg-type]
    assert done["logos_status"] == "error" and "base indisponible" in done["logos_error"]
    assert done.get("status") != "failed"

    # clé refusée : la tâche échoue avant les logos, qui ne sont pas tentés
    async def refused(*args: Any, **kwargs: Any) -> None:
        raise PlanLimitError("clé API refusée")

    monkeypatch.setattr(sync, "sync_fixtures_by_date", refused)
    monkeypatch.setattr(sync, "sync_injuries", refused)
    failed = await scheduled.night_sync(sessions, Provider(), now=NIGHT)  # type: ignore[arg-type]
    assert failed["status"] == "failed" and "logos_status" not in failed
