"""Beat suit l'horloge pilotée de la répétition locale (STATPULSE_REHEARSAL_CLOCK), seulement là."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from celery import Celery
from celery.schedules import crontab

from statpulse_core import clock
from statpulse_core.settings import Settings
from statpulse_worker.app import use_piloted_clock


@pytest.fixture(autouse=True)
def _system_clock() -> Iterator[None]:
    yield
    clock.set_clock(clock.SystemClock())


def _settings(**values: object) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg, arg-type]


def test_beat_follows_the_piloted_clock() -> None:
    # 17:59:30 simulé, à 3600 x : la seconde réelle suivante passe 18:00 (tâche J-1)
    anchor = clock.real_now()
    sim = datetime(2027, 1, 9, 17, 59, 30, tzinfo=UTC)
    settings = _settings(
        statpulse_mode="production",
        statpulse_rehearsal=True,
        statpulse_rehearsal_clock=f"{sim.isoformat()},{anchor.isoformat()},3600",
    )
    celery = Celery("piloted-test")
    assert use_piloted_clock(celery, settings)
    assert celery.conf.beat_max_loop_interval == 1
    assert isinstance(clock.get_clock(), clock.PilotedClock)
    now = celery.now()
    assert now >= sim and now - clock.real_now() > timedelta(days=5)
    day_before = crontab(hour=18, minute=0, app=celery)
    due, _ = day_before.is_due(sim - timedelta(days=1))  # dernier passage : la veille
    assert due  # échéance jugée à l'heure pilotée, pas à l'heure du poste


def test_nothing_changes_outside_the_rehearsal() -> None:
    celery = Celery("plain-test")
    assert not use_piloted_clock(celery, _settings(statpulse_mode="production"))
    assert isinstance(clock.get_clock(), clock.SystemClock)
    assert abs((celery.now() - clock.real_now()).total_seconds()) < 5
