"""Opérations du mode démo : avancer l'horloge simulée, état, remise à zéro.

Toutes ces fonctions travaillent sur des sessions en mode démo (`create_engine(mode="demo")`) :
les tables du journal y désignent le schéma `demo`. `reset` refuse de s'exécuter ailleurs.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core import clock, demo
from statpulse_core.models import (
    DemoClockState,
    LedgerDailyHash,
    LedgerEntry,
    Notification,
    Prediction,
    PredictionSettlement,
)
from statpulse_engine import ledger, schedule, settlement

Sessions = async_sessionmaker[AsyncSession]
DEMO_RUN_LOCK = 727_003  # une seule avance (CLI ou worker) à la fois
CHAIN_TABLES = (
    "prediction_settlements",
    "ledger_daily_hashes",
    "prediction_ledger",
    "predictions",
    "feature_snapshots",
    "model_versions",
)


class NotDemoSession(Exception):
    """Opération démo demandée sur une session qui n'est pas en mode démo."""


async def _require_demo(session: AsyncSession) -> str:
    if await ledger.chain_mode(session) != "demo":
        raise NotDemoSession("session hors mode démo : opération refusée")
    schema = (await session.execute(text("SELECT current_schema()"))).scalar_one()
    if schema != "demo" and not str(schema).endswith("_demo"):
        raise NotDemoSession(f"schéma courant {schema!r} : ce n'est pas un schéma démo")
    return str(schema)


@asynccontextmanager
async def _run_lock(sessions: Sessions, *, wait: bool = True) -> AsyncIterator[bool]:
    """Verrou de session PostgreSQL sur une connexion dédiée, gardée jusqu'à la fin du run.

    La connexion est en autocommit : pas de transaction ouverte pendant le run, et elle ne
    retourne pas au pool tant que le verrou est tenu (sinon une autre session pourrait le
    réacquérir sur la même connexion, les verrous de session étant réentrants).
    """
    engine: AsyncEngine = sessions.kw["bind"]
    async with engine.connect() as raw:
        conn = await raw.execution_options(isolation_level="AUTOCOMMIT")
        sql = "SELECT pg_advisory_lock(:k)" if wait else "SELECT pg_try_advisory_lock(:k)"
        result = (await conn.execute(text(sql).bindparams(k=DEMO_RUN_LOCK))).scalar()
        got = wait or bool(result)
        try:
            yield got
        finally:
            if got:
                await conn.execute(
                    text("SELECT pg_advisory_unlock(:k)").bindparams(k=DEMO_RUN_LOCK)
                )


async def last_entry_time(session: AsyncSession) -> datetime | None:
    await _require_demo(session)
    return (await session.execute(select(func.max(LedgerEntry.created_at)))).scalar()


async def _run_until(
    sessions: Sessions, target: datetime | None, delta: timedelta, *, wait: bool = True
) -> dict[str, Any]:
    async with _run_lock(sessions, wait=wait) as got:
        if not got:  # worker : une avance est déjà en cours, ce tick s'efface
            return {"skipped": "avance démo déjà en cours", "errors": []}
        async with sessions() as session:
            await _require_demo(session)
            state = await demo.get_state(session)
            if state is None:
                raise demo.DemoNotStarted("lancer d'abord : statpulse demo start --date AAAA-MM-JJ")
            start = state.processed_until
            current = demo.clock_of(state).now()
        end = target if target is not None else max(current, start) + delta
        done: dict[str, Any] = {"errors": []}
        if end > start:
            done = await schedule.run_window(sessions, start, end)
        async with sessions() as session, session.begin():
            if target is None:  # avance manuelle : l'horloge saute à `end`
                clock.set_clock(await demo.move_to(session, end))
            await demo.set_processed(session, max(end, start))
        return {**done, "now": end.isoformat()}


async def advance(sessions: Sessions, delta: timedelta) -> dict[str, Any]:
    """Avance l'heure simulée de `delta` en exécutant les échéances, chacune à son heure."""
    return await _run_until(sessions, None, delta)


async def tick(sessions: Sessions) -> dict[str, Any]:
    """Worker démo : exécute ce qui est dû jusqu'à l'heure simulée courante.

    Sans effet (et sans erreur) si la démo n'est pas démarrée ou si sa vitesse en base est
    nulle (avance manuelle) ; ne fait jamais la queue derrière une avance en cours.
    """
    async with sessions() as session:
        await _require_demo(session)
        state = await demo.get_state(session)
        if state is None:
            return {"skipped": "démo non démarrée", "errors": []}
        if state.speed <= 0:
            return {"skipped": "vitesse nulle : avance manuelle", "errors": []}
        now = demo.clock_of(state).now()
    return await _run_until(sessions, now, timedelta(), wait=False)


async def status(sessions: Sessions) -> dict[str, Any]:
    async with sessions() as session:
        await _require_demo(session)
        state = await session.get(DemoClockState, demo.ROW_ID)
        if state is None:
            return {"started": False}

        async def count(model: Any) -> int:
            return int(
                (await session.execute(select(func.count()).select_from(model))).scalar_one()
            )

        record = await settlement.track_record(session)
        return {
            "started": True,
            "now": demo.clock_of(state).now().isoformat(),
            "speed": state.speed,
            "processed_until": state.processed_until.isoformat(),
            "entries": await count(LedgerEntry),
            "predictions": await count(Prediction),
            "settlements": await count(PredictionSettlement),
            "track_record": asdict(record),
        }


async def start(sessions: Sessions, when: datetime, speed: float = 0.0) -> str | None:
    """Démarre l'horloge démo à `when`, sauf si la démo a déjà été exécutée au-delà.

    Repartir avant ce qui a déjà tourné (lignes du journal, tâches exécutées, jour scellé)
    produirait des lignes datées après des coups d'envoi : il faut d'abord `reset`. Renvoie
    l'instant qui bloque, ou None si l'horloge a été démarrée.
    """
    async with _run_lock(sessions) as _, sessions() as session, session.begin():
        await _require_demo(session)
        limits: list[datetime] = []
        last = await last_entry_time(session)
        if last is not None:
            limits.append(last)
        state = await demo.get_state(session)
        if state is not None:
            limits.append(state.processed_until)
        sealed = (await session.execute(select(func.max(LedgerDailyHash.day)))).scalar()
        if sealed is not None:
            limits.append(datetime.combine(sealed + timedelta(days=1), time(0), tzinfo=UTC))
        blocking = max(limits) if limits else None
        if blocking is not None and when < blocking:
            return blocking.isoformat()
        await demo.start(session, when, speed)
        return None


async def reset(sessions: Sessions) -> str:
    """Vide la chaîne démo (triggers d'ajout seul suspendus le temps du TRUNCATE) et l'horloge.

    Sous le verrou des avances : jamais au milieu d'un `tick` ou d'un `advance`.
    """
    async with _run_lock(sessions) as _, sessions() as session, session.begin():
        schema = await _require_demo(session)
        names = ", ".join(f'"{schema}".{t}' for t in CHAIN_TABLES)
        for table in CHAIN_TABLES:
            await session.execute(text(f'ALTER TABLE "{schema}".{table} DISABLE TRIGGER USER'))
        await session.execute(text(f"TRUNCATE {names} RESTART IDENTITY"))
        for table in CHAIN_TABLES:
            await session.execute(text(f'ALTER TABLE "{schema}".{table} ENABLE TRIGGER USER'))
        state = await session.get(DemoClockState, demo.ROW_ID)
        if state is not None:
            await session.delete(state)
        # notifications démo : leurs clés (`update:<seq>`) renverraient à l'ancienne chaîne
        await session.execute(delete(Notification).where(Notification.mode == "demo"))
    return schema
