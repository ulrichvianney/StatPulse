"""Horloge de production pilotée (répétition locale) : réservée à STATPULSE_REHEARSAL=true."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

from statpulse_core import clock, demo
from statpulse_core.settings import Settings

ENV = (
    "STATPULSE_REHEARSAL",
    "STATPULSE_REHEARSAL_CLOCK",
    "STATPULSE_MODE",
    "API_SPORTS_BASE_URL",
    "API_SPORTS_MEDIA_URL",
    "LEDGER_PUBLISH_API_URL",
)


def _piloted(days_ahead: int = 10, speed: int = 60) -> str:
    """Ancrage sur l'instant réel, heure simulée en avance : jamais dépendant de la date du jour."""
    real = clock.real_now()
    return f"{(real + timedelta(days=days_ahead)).isoformat()},{real.isoformat()},{speed}"


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    yield
    clock.set_clock(clock.SystemClock())
    clock.shift_real_time(None)


def test_parse_and_advance(monkeypatch: pytest.MonkeyPatch) -> None:
    piloted = clock.parse_piloted("2027-01-09T17:00:00Z,2026-12-29T21:30:00+00:00,60")
    assert piloted.mode == "normal" and piloted.speed == 60
    wall = datetime(2026, 12, 29, 21, 31, tzinfo=UTC)  # une minute réelle plus tard
    monkeypatch.setattr(clock, "_wall_now", lambda: wall)
    assert piloted.now() == datetime(2027, 1, 9, 18, 0, tzinfo=UTC)  # une heure simulée
    monkeypatch.setattr(clock, "_wall_now", lambda: wall - timedelta(hours=1))
    assert piloted.now() == piloted.sim_anchor  # jamais avant l'ancrage
    assert clock.parse_piloted("2027-01-09T17:00:00Z,2026-12-29T21:30:00Z").speed == 1.0


@pytest.mark.parametrize(
    "text",
    [
        "2027-01-09T17:00:00Z",
        "2027-01-09T17:00:00,2026-12-29T21:30:00Z",  # sans fuseau
        "2027-01-09T17:00:00Z,2026-12-29T21:30:00Z,-1",
        "2027-01-09T17:00:00Z,2026-12-29T21:30:00Z,61",  # au-delà, Beat fond des échéances
        "2026-12-28T17:00:00Z,2026-12-29T21:30:00Z,1",  # heure simulée dans le passé
        "demain,maintenant,1",
    ],
)
def test_invalid_values_are_refused(text: str) -> None:
    with pytest.raises(ValueError):
        clock.parse_piloted(text)


def test_only_for_the_rehearsal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATPULSE_MODE", "production")
    monkeypatch.setenv("STATPULSE_REHEARSAL_CLOCK", _piloted())
    with pytest.raises(ValueError, match="réservée à la répétition"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("STATPULSE_REHEARSAL", "true")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.statpulse_production and settings.piloted_clock is not None
    monkeypatch.setenv("STATPULSE_MODE", "demo")
    with pytest.raises(ValueError, match="mode démo"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("STATPULSE_MODE", "normal")
    monkeypatch.setenv("STATPULSE_REHEARSAL_CLOCK", "n'importe quoi")
    with pytest.raises(ValueError):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("STATPULSE_REHEARSAL_CLOCK", "")
    assert Settings(_env_file=None).piloted_clock is None  # type: ignore[call-arg]


def test_production_clock_shifts_the_whole_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """Worker et CLI : heure de l'application ET heure « réelle » (ingestion, quota, fenêtres)
    sur l'heure pilotée, comme le simulateur d'API-Sports ; rien ne change sans la variable."""
    monkeypatch.setenv("STATPULSE_MODE", "production")
    monkeypatch.setenv("STATPULSE_REHEARSAL", "true")
    monkeypatch.setenv("STATPULSE_REHEARSAL_CLOCK", _piloted(days_ahead=10))
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    wall = datetime.now(UTC)
    installed = asyncio.run(demo.load_clock(None, settings))  # type: ignore[arg-type]
    assert isinstance(installed, clock.PilotedClock) and clock.get_clock() is installed
    for current in (clock.now(), clock.real_now()):
        assert current - wall > timedelta(days=9)
    monkeypatch.delenv("STATPULSE_REHEARSAL_CLOCK")
    plain = demo.install_production_clock(Settings(_env_file=None))  # type: ignore[call-arg]
    assert isinstance(plain, clock.SystemClock)
    assert abs((clock.real_now() - datetime.now(UTC)).total_seconds()) < 5
