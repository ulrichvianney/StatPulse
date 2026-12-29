"""État du mode démonstration : horloge simulée partagée (table `demo_clock`).

- `start` : place l'horloge à une date passée (aucune donnée de la chaîne démo n'est touchée).
- `load_clock` : installe l'horloge du mode courant pour ce processus (API, worker, CLI).
- `set_processed` / `move_to` : utilisés par `statpulse demo advance` et le worker démo.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core.clock import (
    Clock,
    DemoClock,
    SystemClock,
    real_now,
    set_clock,
    shift_real_time,
)
from statpulse_core.models import DemoClockState
from statpulse_core.settings import Settings, get_settings

ROW_ID = 1


class DemoNotStarted(Exception):
    """Mode démo demandé, mais l'horloge n'a pas été démarrée (`statpulse demo start`)."""


def clock_of(state: DemoClockState) -> DemoClock:
    return DemoClock(state.sim_anchor.astimezone(UTC), state.real_anchor, state.speed)


async def get_state(session: AsyncSession) -> DemoClockState | None:
    return await session.get(DemoClockState, ROW_ID)


async def start(session: AsyncSession, sim_start: datetime, speed: float = 0.0) -> DemoClock:
    """(Re)démarre l'horloge démo à `sim_start` ; rien n'a encore été exécuté avant cette date.

    Une date sans fuseau (ex. `STATPULSE_DEMO_START=2025-01-15T08:00:00`) est lue en UTC.
    """
    if sim_start.tzinfo is None:
        sim_start = sim_start.replace(tzinfo=UTC)
    sim_start = sim_start.astimezone(UTC)
    state = await get_state(session)
    if state is None:
        state = DemoClockState(id=ROW_ID)
        session.add(state)
    state.sim_anchor = sim_start
    state.real_anchor = real_now()
    state.speed = speed
    state.processed_until = sim_start
    await session.flush()
    return clock_of(state)


async def move_to(session: AsyncSession, sim_now: datetime) -> DemoClock:
    """Réancre l'horloge : l'heure simulée vaut `sim_now` maintenant (avance manuelle)."""
    state = await get_state(session)
    if state is None:
        raise DemoNotStarted("lancer d'abord : statpulse demo start --date AAAA-MM-JJ")
    state.sim_anchor = sim_now.astimezone(UTC)
    state.real_anchor = real_now()
    await session.flush()
    return clock_of(state)


async def set_processed(session: AsyncSession, until: datetime) -> None:
    state = await get_state(session)
    if state is None:
        raise DemoNotStarted("horloge démo absente")
    state.processed_until = until.astimezone(UTC)
    await session.flush()


def install_production_clock(settings: Settings | None = None) -> Clock:
    """Horloge de la chaîne de production : l'heure réelle, sauf pendant la répétition locale
    (STATPULSE_REHEARSAL_CLOCK), où l'heure pilotée décale aussi `real_now()` (worker, CLI)."""
    settings = settings or get_settings()
    piloted = settings.piloted_clock if settings.statpulse_mode != "demo" else None
    clock: Clock = piloted or SystemClock()
    set_clock(clock)
    shift_real_time(piloted)
    return clock


async def load_clock(session: AsyncSession, settings: Settings | None = None) -> Clock:
    """Installe et renvoie l'horloge du mode configuré (`STATPULSE_MODE`)."""
    settings = settings or get_settings()
    if settings.statpulse_mode != "demo":
        return install_production_clock(settings)
    shift_real_time(None)
    state = await get_state(session)
    if state is None:
        if settings.statpulse_demo_start is None:
            raise DemoNotStarted(
                "mode démo sans horloge : statpulse demo start --date AAAA-MM-JJ "
                "(ou STATPULSE_DEMO_START)"
            )
        demo = await start(session, settings.statpulse_demo_start, settings.statpulse_demo_speed)
        await session.commit()
    else:
        demo = clock_of(state)
    set_clock(demo)
    return demo
