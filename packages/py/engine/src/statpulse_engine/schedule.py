"""Tâches planifiées du moteur, communes au worker et au mode démo.

Chaque tâche est idempotente (deux exécutions = un seul effet) et passe par les gardes du
journal :

- `publish_day_before` : pronostics « J-1 » (`provisional`) des matchs du lendemain, à 18 h UTC ;
- `recalc_near_kickoff` : à partir de 45 min avant un match, recalcul ; nouvelle ligne
  `supersede` (`final`) seulement si une probabilité 1N2 bouge d'au moins 0,5 point ; si le match
  n'a encore aucun pronostic, publication tardive (`final`) ;
- `settle` : règlement 3 h après le coup d'envoi (voir `settlement`) ;
- `seal` : hash du jour écoulé, à 00:05 UTC.

`run_window(sessions, start, end)` exécute dans l'ordre chronologique toutes les échéances
comprises dans `]start, end]`, chacune « à son heure » : c'est ce que fait le mode démo quand
l'horloge simulée avance.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core import clock
from statpulse_core.models import Fixture, LedgerEntry, Prediction
from statpulse_engine import ledger, service, settlement
from statpulse_engine.config import CONFIG_C, ModelConfig
from statpulse_engine.features import FeatureError
from statpulse_engine.predictor import EngineError

Sessions = async_sessionmaker[AsyncSession]

DAY_BEFORE_AT = time(18, 0)
SEAL_AT = time(0, 5)
NEAR_KICKOFF = timedelta(minutes=45)
MOVE_THRESHOLD = 0.005  # 0,5 point de probabilité
EXPECTED_ERRORS = (
    FeatureError,
    EngineError,
    service.PublishConflict,
    ledger.LedgerError,
    IntegrityError,
)


async def publish_day_before(
    sessions: Sessions, day: date, *, now: datetime | None = None, config: ModelConfig = CONFIG_C
) -> dict[str, Any]:
    """Pronostics J-1 des matchs du jour UTC `day`."""
    return await service.predict_day(sessions, day, now=now, config=config)


async def _alive_prediction(
    session: AsyncSession, fixture_id: int, config: ModelConfig
) -> tuple[int, Prediction] | None:
    seq = await service.alive_entry(session, fixture_id, config.config_hash())
    if seq is None:
        return None
    entry = await session.get(LedgerEntry, seq)
    assert entry is not None and entry.prediction_id is not None
    prediction = await session.get(Prediction, entry.prediction_id)
    assert prediction is not None
    return seq, prediction


async def recalc_fixture(
    sessions: Sessions, fixture_id: int, *, now: datetime | None = None,
    config: ModelConfig = CONFIG_C,
) -> str:  # fmt: skip
    """Recalcul d'un match proche du coup d'envoi ; renvoie ce qui a été fait."""
    when = now or clock.now()
    async with sessions() as session, session.begin():
        demo = await ledger.chain_mode(session) == "demo"
        fixture = await session.get(Fixture, fixture_id)
        if fixture is None or fixture.kickoff_at <= when:
            return "skipped_started"
        computed = await service.compute(session, fixture_id, when, config, replay=demo)
        alive = await _alive_prediction(session, fixture_id, config)
        if alive is None:
            await service.publish(session, computed, status="final", now=now)
            return "published_late"
        seq, current = alive
        p = computed.prediction
        moved = max(
            abs(p.p_home - current.p_home),
            abs(p.p_draw - current.p_draw),
            abs(p.p_away - current.p_away),
        )
        if moved < MOVE_THRESHOLD:
            return "unchanged"
        await service.publish(
            session,
            computed,
            status="final",
            supersede_seq=seq,
            reason=f"recalcul avant le match : probabilités modifiées de {100 * moved:.1f} pt",
            now=now,
        )
        return "superseded"


async def recalc_near_kickoff(
    sessions: Sessions, *, now: datetime | None = None, config: ModelConfig = CONFIG_C
) -> dict[str, Any]:
    """Recalcule les matchs qui commencent dans les 45 prochaines minutes."""
    when = now or clock.now()
    async with sessions() as session:
        demo = await ledger.chain_mode(session) == "demo"
        ids = (
            await session.execute(
                select(Fixture.id).where(
                    Fixture.kickoff_at > when,
                    Fixture.kickoff_at <= when + NEAR_KICKOFF,
                    Fixture.status.in_(service.DEMO_PLAYABLE if demo else service.SCHEDULED),
                )
            )
        ).scalars().all()  # fmt: skip
    counts: Counter[str] = Counter()
    errors: list[str] = []
    for fixture_id in ids:
        try:
            counts[await recalc_fixture(sessions, fixture_id, now=now, config=config)] += 1
        except EXPECTED_ERRORS as exc:
            errors.append(f"{fixture_id}: {exc}")
    return {**counts, "errors": errors}


async def settle(sessions: Sessions, *, now: datetime | None = None) -> dict[str, Any]:
    async with sessions() as session, session.begin():
        return {"settled": await settlement.settle_due(session, now)}


async def seal(sessions: Sessions, *, now: datetime | None = None) -> dict[str, Any]:
    today = (now or clock.now()).date()
    async with sessions() as session, session.begin():
        return {"sealed": await ledger.seal_days(session, today)}


@dataclass(frozen=True, order=True)
class Slot:
    when: datetime
    order: int  # à la même heure : scellement, règlement, recalcul, J-1
    kind: str
    target: Any


async def slots(sessions: Sessions, start: datetime, end: datetime) -> list[Slot]:
    """Échéances de `]start, end]`, triées."""
    found: list[Slot] = []
    day = start.date() - timedelta(days=1)
    while day <= end.date():
        for at, order, kind, target in (
            (SEAL_AT, 0, "seal", day),
            (DAY_BEFORE_AT, 3, "day_before", day + timedelta(days=1)),
        ):
            when = datetime.combine(day, at, tzinfo=UTC)
            if start < when <= end:
                found.append(Slot(when, order, kind, target))
        day += timedelta(days=1)
    async with sessions() as session:
        demo = await ledger.chain_mode(session) == "demo"
        rows = (
            await session.execute(
                select(Fixture.id, Fixture.kickoff_at, Fixture.status).where(
                    Fixture.kickoff_at > start - settlement.SETTLE_DELAY,
                    Fixture.kickoff_at <= end + NEAR_KICKOFF,
                )
            )
        ).all()
    playable = service.DEMO_PLAYABLE if demo else service.SCHEDULED
    for fixture_id, kickoff, status in rows:
        near = kickoff - NEAR_KICKOFF
        # un match reporté ou annulé n'est pas recalculé (il serait refusé à chaque fenêtre)
        if start < near <= end and status in playable:
            found.append(Slot(near, 2, "near_kickoff", fixture_id))
        settle_at = kickoff + settlement.SETTLE_DELAY
        if start < settle_at <= end:
            found.append(Slot(settle_at, 1, "settle", fixture_id))
    return sorted(found, key=lambda s: (s.when, s.order, str(s.target)))


async def run_window(
    sessions: Sessions, start: datetime, end: datetime, *, config: ModelConfig = CONFIG_C
) -> dict[str, Any]:
    """Exécute, chacune à son heure, toutes les échéances de `]start, end]`."""
    totals: Counter[str] = Counter()
    errors: list[str] = []
    for slot in await slots(sessions, start, end):
        if slot.kind == "seal":
            totals["sealed"] += (await seal(sessions, now=slot.when))["sealed"]
        elif slot.kind == "settle":
            totals["settled"] += (await settle(sessions, now=slot.when))["settled"]
        elif slot.kind == "near_kickoff":
            try:
                totals[
                    await recalc_fixture(sessions, slot.target, now=slot.when, config=config)
                ] += 1
            except EXPECTED_ERRORS as exc:
                errors.append(f"{slot.target}: {exc}")
        else:
            done = await publish_day_before(sessions, slot.target, now=slot.when, config=config)
            totals["published"] += done["published"]
            errors.extend(done["errors"])
    return {**totals, "errors": errors}
