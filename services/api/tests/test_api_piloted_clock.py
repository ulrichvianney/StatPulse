"""L'API prend l'heure pilotée de la répétition locale (STATPULSE_REHEARSAL_CLOCK), seulement là ;
comptes et jetons restent à l'heure réelle."""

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
    clock.shift_real_time(None)


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in (
        "STATPULSE_REHEARSAL",
        "STATPULSE_REHEARSAL_CLOCK",
        "API_SPORTS_BASE_URL",
        "API_SPORTS_MEDIA_URL",
        "LEDGER_PUBLISH_API_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STATPULSE_MODE", "production")
    return monkeypatch


async def _now_after_startup(settings: Settings) -> datetime:
    app = create_app(mode="normal", store=MemoryStore(), settings=settings)
    async with app.router.lifespan_context(app):  # démarrage : horloge installée
        return (await app_time(None, "normal")).now  # type: ignore[arg-type]


async def test_app_time_follows_the_piloted_clock(production: pytest.MonkeyPatch) -> None:
    real = clock.real_now()
    sim = real + timedelta(days=10)
    production.setenv("STATPULSE_REHEARSAL", "true")
    production.setenv("STATPULSE_REHEARSAL_CLOCK", f"{sim.isoformat()},{real.isoformat()},1")
    now = await _now_after_startup(Settings(_env_file=None))  # type: ignore[call-arg]
    assert sim <= now < sim + timedelta(minutes=5)
    # comptes, jetons, liens d'e-mail : l'heure réelle n'est pas décalée dans l'API
    assert abs((clock.real_now() - datetime.now(UTC)).total_seconds()) < 5


async def test_app_time_is_real_without_it(production: pytest.MonkeyPatch) -> None:
    now = await _now_after_startup(Settings(_env_file=None))  # type: ignore[call-arg]
    assert abs((now - clock.real_now()).total_seconds()) < 5
