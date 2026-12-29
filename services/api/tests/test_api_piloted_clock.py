"""L'API prend l'heure pilotée de la répétition locale (STATPULSE_REHEARSAL_CLOCK), seulement là."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

from statpulse_api.main import create_app
from statpulse_api.runtime import MemoryStore, app_time
from statpulse_core import clock
from statpulse_core.settings import Settings


@pytest.fixture(autouse=True)
def _system_clock() -> Iterator[None]:
    yield
    clock.set_clock(clock.SystemClock())


async def _now_after_startup(settings: Settings) -> datetime:
    app = create_app(mode="normal", store=MemoryStore(), settings=settings)
    async with app.router.lifespan_context(app):  # démarrage : horloge installée
        return (await app_time(None, "normal")).now  # type: ignore[arg-type]


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in ("STATPULSE_REHEARSAL", "STATPULSE_REHEARSAL_CLOCK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STATPULSE_MODE", "production")
    return monkeypatch


async def test_app_time_follows_the_piloted_clock(production: pytest.MonkeyPatch) -> None:
    sim = datetime(2027, 1, 9, 17, 0, tzinfo=UTC)
    production.setenv("STATPULSE_REHEARSAL", "true")
    production.setenv(
        "STATPULSE_REHEARSAL_CLOCK", f"{sim.isoformat()},{clock.real_now().isoformat()},1"
    )
    now = await _now_after_startup(Settings(_env_file=None))  # type: ignore[call-arg]
    assert sim <= now < sim + timedelta(minutes=5)


async def test_app_time_is_real_without_it(production: pytest.MonkeyPatch) -> None:
    now = await _now_after_startup(Settings(_env_file=None))  # type: ignore[call-arg]
    assert abs((now - clock.real_now()).total_seconds()) < 5
