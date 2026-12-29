"""Horloge de production pilotée (répétition locale) : réservée à STATPULSE_REHEARSAL=true."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from statpulse_core import clock, demo
from statpulse_core.settings import Settings

PILOTED = "2027-01-09T17:00:00Z,2026-12-29T21:30:00+00:00,60"


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    for name in ("STATPULSE_REHEARSAL", "STATPULSE_REHEARSAL_CLOCK", "STATPULSE_MODE"):
        monkeypatch.delenv(name, raising=False)
    yield
    clock.set_clock(clock.SystemClock())


def test_parse_and_advance(monkeypatch: pytest.MonkeyPatch) -> None:
    piloted = clock.parse_piloted(PILOTED)
    assert piloted.mode == "normal" and piloted.speed == 60
    real = datetime(2026, 12, 29, 21, 31, tzinfo=UTC)  # une minute réelle plus tard
    monkeypatch.setattr(clock, "real_now", lambda: real)
    assert piloted.now() == datetime(2027, 1, 9, 18, 0, tzinfo=UTC)  # une heure simulée
    monkeypatch.setattr(clock, "real_now", lambda: real - timedelta(hours=1))
    assert piloted.now() == piloted.sim_anchor  # jamais avant l'ancrage
    assert clock.parse_piloted("2027-01-09T17:00:00Z,2026-12-29T21:30:00Z").speed == 1.0


@pytest.mark.parametrize(
    "text",
    [
        "2027-01-09T17:00:00Z",
        "2027-01-09T17:00:00,2026-12-29T21:30:00Z",  # sans fuseau
        "2027-01-09T17:00:00Z,2026-12-29T21:30:00Z,-1",
        "2027-01-09T17:00:00Z,2026-12-29T21:30:00Z,5000",
        "demain,maintenant,1",
    ],
)
def test_invalid_values_are_refused(text: str) -> None:
    with pytest.raises(ValueError):
        clock.parse_piloted(text)


def test_only_for_the_rehearsal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATPULSE_MODE", "production")
    monkeypatch.setenv("STATPULSE_REHEARSAL_CLOCK", PILOTED)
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


def test_load_clock_installs_the_piloted_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATPULSE_MODE", "production")
    monkeypatch.setenv("STATPULSE_REHEARSAL", "true")
    monkeypatch.setenv("STATPULSE_REHEARSAL_CLOCK", PILOTED)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    installed = asyncio.run(demo.load_clock(None, settings))  # type: ignore[arg-type]
    assert isinstance(installed, clock.PilotedClock) and clock.get_clock() is installed
    assert clock.now() >= datetime(2027, 1, 9, 17, tzinfo=UTC)
    # ingestion, quota et comptes : toujours l'heure réelle
    assert clock.now() - clock.real_now() > timedelta(days=1)
    monkeypatch.delenv("STATPULSE_REHEARSAL_CLOCK")
    plain = asyncio.run(demo.load_clock(None, Settings(_env_file=None)))  # type: ignore[arg-type, call-arg]
    assert isinstance(plain, clock.SystemClock)
