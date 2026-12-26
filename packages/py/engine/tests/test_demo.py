"""Mode démo : chaîne séparée, horloge simulée, tâches exécutées à leur heure.

Tests obligatoires (prompt phase 3) : en mode normal, aucune ligne démo n'est lisible par le
track record ; en mode démo, aucune écriture dans la chaîne de production.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from engine_db_support import load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from statpulse_core import clock, demo
from statpulse_core.db import normalize_async_url
from statpulse_core.models import LedgerEntry, Prediction, PredictionSettlement
from statpulse_engine import demo_ops, ledger, schedule, settlement

START = datetime(2024, 11, 8, 8, 0, tzinfo=UTC)  # matchs synthétiques le samedi 9


@pytest_asyncio.fixture
async def chains(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> AsyncIterator[tuple[AsyncEngine, AsyncEngine]]:
    """Base de test chargée (matchs joués) + moteur en mode démo sur le même schéma."""
    engine, schema = migrated
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref)
    url = normalize_async_url(os.environ["TEST_DATABASE_URL"])
    demo_engine = create_async_engine(
        url,
        connect_args={
            "server_settings": {"search_path": f"{schema}_demo,{schema}", "statpulse.mode": "demo"}
        },
    )
    try:
        yield engine, demo_engine
    finally:
        clock.set_clock(clock.SystemClock())
        await demo_engine.dispose()


def _sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def _count(engine: AsyncEngine, model: Any) -> int:
    async with AsyncSession(engine) as session:
        return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


async def _start_and_advance(demo_engine: AsyncEngine, days: float = 2) -> dict[str, Any]:
    sessions = _sessions(demo_engine)
    async with sessions() as session, session.begin():
        await demo.start(session, START)
    return await demo_ops.advance(sessions, timedelta(days=days))


async def test_demo_writes_never_reach_the_production_chain(
    chains: tuple[AsyncEngine, AsyncEngine],
) -> None:
    engine, demo_engine = chains
    done = await _start_and_advance(demo_engine)
    assert done["published"] > 0 and done["settled"] > 0 and done["sealed"] >= 1
    assert done["errors"] == []
    # la chaîne démo est remplie, la production n'a rien reçu
    assert await _count(demo_engine, LedgerEntry) > 0
    assert await _count(demo_engine, PredictionSettlement) == done["settled"]
    for model in (LedgerEntry, Prediction, PredictionSettlement):
        assert await _count(engine, model) == 0
    # les deux chaînes se vérifient ; la démo part de son propre genesis
    async with AsyncSession(demo_engine) as session:
        report = await ledger.verify(session)
        first = await session.get(LedgerEntry, 1)
    assert report.ok and report.sealed_days_checked >= 1
    assert first is not None and first.prev_hash == ledger.DEMO_GENESIS_HASH
    assert first.created_at == START.replace(hour=18)  # J-1 à 18 h UTC, heure simulée
    async with AsyncSession(engine) as session:
        assert (await ledger.verify(session)).ok


async def test_normal_mode_track_record_never_sees_demo_rows(
    chains: tuple[AsyncEngine, AsyncEngine],
) -> None:
    engine, demo_engine = chains
    await _start_and_advance(demo_engine)
    async with AsyncSession(demo_engine) as session:
        demo_record = await settlement.track_record(session)
    async with AsyncSession(engine) as session:
        normal_record = await settlement.track_record(session)
    assert demo_record.settled > 0 and demo_record.log_loss is not None
    assert demo_record.calibration and demo_record.by_competition
    assert not demo_record.enough_data  # < 200 réglés : dit explicitement
    assert normal_record.settled == 0 and normal_record.log_loss is None


async def test_database_refuses_cross_chain_writes(
    chains: tuple[AsyncEngine, AsyncEngine], migrated: tuple[AsyncEngine, str]
) -> None:
    engine, demo_engine = chains
    _, schema = migrated
    insert = (
        "INSERT INTO {table} (model_version, config, config_hash, code_hash, training_period)"
        " VALUES ('x', '{{}}', 'a', 'b', '{{}}')"
    )
    with pytest.raises(DBAPIError, match="écriture refusée"):  # démo -> production
        async with demo_engine.begin() as conn:
            await conn.execute(text(insert.format(table=f'"{schema}".model_versions')))
    with pytest.raises(DBAPIError, match="écriture refusée"):  # production -> démo
        async with engine.begin() as conn:
            await conn.execute(text(insert.format(table=f'"{schema}_demo".model_versions')))


async def test_advance_and_tasks_are_idempotent(
    chains: tuple[AsyncEngine, AsyncEngine],
) -> None:
    _, demo_engine = chains
    await _start_and_advance(demo_engine)
    sessions = _sessions(demo_engine)
    entries = await _count(demo_engine, LedgerEntry)
    settled = await _count(demo_engine, PredictionSettlement)
    # rejouer la même fenêtre et chaque tâche : aucun nouvel effet
    again = await schedule.run_window(sessions, START, START + timedelta(days=2))
    assert again.get("published", 0) == 0 and again.get("settled", 0) == 0
    assert (await schedule.settle(sessions, now=START + timedelta(days=2)))["settled"] == 0
    assert await _count(demo_engine, LedgerEntry) == entries
    assert await _count(demo_engine, PredictionSettlement) == settled
    # tick à l'heure simulée courante (vitesse 0) : rien à faire
    tick = await demo_ops.tick(sessions)
    assert tick == {"skipped": "vitesse nulle : avance manuelle", "errors": []}
    # une avance en cours : le tick du worker ne fait pas la queue
    async with sessions() as session, session.begin():
        await demo.start(session, START + timedelta(days=2), speed=24)
    async with demo_ops._run_lock(sessions) as got:
        assert got
        busy = await demo_ops.tick(sessions)
    assert busy["skipped"] == "avance démo déjà en cours"
    status = await demo_ops.status(sessions)
    assert status["entries"] == entries and status["track_record"]["settled"] == settled


async def test_reset_empties_only_the_demo_chain(
    chains: tuple[AsyncEngine, AsyncEngine],
) -> None:
    engine, demo_engine = chains
    await _start_and_advance(demo_engine, days=1)
    assert await _count(demo_engine, LedgerEntry) > 0
    # repartir avant ce qui a déjà tourné est refusé sans reset (lignes, tâches, jour scellé)
    blocking = await demo_ops.start(_sessions(demo_engine), START + timedelta(hours=12))
    assert blocking is not None and datetime.fromisoformat(blocking) >= START + timedelta(days=1)
    assert await demo_ops.start(_sessions(demo_engine), START + timedelta(days=1)) is None
    await demo_ops.reset(_sessions(demo_engine))
    assert await _count(demo_engine, LedgerEntry) == 0
    assert (await demo_ops.status(_sessions(demo_engine)))["started"] is False
    # la production refuse toujours toute suppression, et reset refuse une session normale
    with pytest.raises(demo_ops.NotDemoSession):
        await demo_ops.reset(_sessions(engine))
    # après reset, la chaîne démo repart de son genesis
    await _start_and_advance(demo_engine, days=1)
    async with AsyncSession(demo_engine) as session:
        assert (await ledger.verify(session)).ok
