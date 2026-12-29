"""Beat et les tâches suivent l'horloge pilotée de la répétition locale, seulement là."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from celery import Celery
from celery.beat import PersistentScheduler
from celery.schedules import crontab

from statpulse_core import clock, demo
from statpulse_core.models.base import utcnow
from statpulse_core.settings import Settings, get_settings
from statpulse_providers.quota import utc_today
from statpulse_worker import app as worker_app
from statpulse_worker import tasks
from statpulse_worker.app import PRODUCTION_SCHEDULE, use_piloted_clock


@pytest.fixture(autouse=True)
def _system_clock() -> Iterator[None]:
    yield
    clock.set_clock(clock.SystemClock())
    clock.shift_real_time(None)


def _piloted(sim: datetime, speed: int = 60) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        statpulse_mode="normal",
        statpulse_rehearsal=True,
        statpulse_rehearsal_clock=f"{sim.isoformat()},{clock.real_now().isoformat()},{speed}",
    )


def _ten_days_ahead_at(hour: int, minute: int, second: int = 0) -> datetime:
    day = (datetime.now(UTC) + timedelta(days=10)).date()
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=UTC)


def test_beat_judges_crontabs_at_the_piloted_time() -> None:
    sim = _ten_days_ahead_at(18, 0, 30)  # 30 s après l'échéance quotidienne de J-1
    celery = Celery("piloted-test")
    celery.conf.beat_schedule = dict(PRODUCTION_SCHEDULE)
    assert use_piloted_clock(celery, _piloted(sim))
    assert celery.conf.beat_max_loop_interval == 1
    day_before = celery.conf.beat_schedule["day-before"]["schedule"]
    assert day_before.now() >= sim
    due, _ = day_before.is_due(sim - timedelta(days=1))  # dernier passage : la veille
    # échéance jugée à l'heure pilotée : à l'heure réelle, ce dernier passage (veille simulée,
    # dans 9 jours) serait dans le futur et rien ne serait dû
    assert due
    real_due, _ = crontab(hour=18, minute=0, app=celery).is_due(sim - timedelta(days=1))
    assert not real_due
    # expiration des tâches à l'heure du système, plannings du module intacts
    assert abs((celery.now() - datetime.now(UTC)).total_seconds()) < 5
    assert PRODUCTION_SCHEDULE["day-before"]["schedule"].nowfun is None


def test_piloted_crontabs_survive_the_beat_schedule_file(tmp_path: Path) -> None:
    """Beat relit ses entrées depuis son fichier (`--schedule`, pickle) : l'heure pilotée doit
    survivre à l'écriture et à la réouverture, sinon plus rien n'est dû avant que l'heure du
    système rattrape l'heure simulée."""
    sim = _ten_days_ahead_at(18, 0, 30)
    celery = Celery("piloted-file-test")
    celery.conf.beat_schedule = {"day-before": dict(PRODUCTION_SCHEDULE["day-before"])}
    assert use_piloted_clock(celery, _piloted(sim))
    path = str(tmp_path / "celerybeat-schedule")
    for _ in range(2):  # écriture, réouverture, réécriture
        scheduler = PersistentScheduler(app=celery, schedule_filename=path, lazy=True)
        scheduler.setup_schedule()
        scheduler.sync()
        entry = scheduler.schedule["day-before"]
        assert entry.schedule.nowfun is clock.now
        assert entry.schedule.now() >= sim
        scheduler.close()


def test_default_timestamps_and_quota_follow_the_piloted_time() -> None:
    """Dans le worker, les horodatages par défaut (JobRun.started_at...), le jour du quota et
    la surveillance vivent à la même heure : sinon toutes les tâches paraissent en retard."""
    sim = _ten_days_ahead_at(12, 0)
    assert use_piloted_clock(Celery("stamps-test"), _piloted(sim))
    assert utcnow() >= sim and clock.real_now() >= sim
    assert utc_today() == sim.date()
    assert abs((clock.wall_now() - datetime.now(UTC)).total_seconds()) < 5


def test_scheduled_tasks_run_at_the_piloted_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Une tâche planifiée (run_scheduled) relit l'horloge pilotée, même si une tâche
    précédente du même processus a laissé l'heure réelle."""
    sim = _ten_days_ahead_at(17, 15)
    monkeypatch.setattr(tasks, "create_engine", lambda **_: _FakeEngine())
    monkeypatch.setattr(tasks, "create_session_factory", lambda engine: None)
    monkeypatch.setattr(demo, "get_settings", lambda: _piloted(sim))
    clock.set_clock(clock.SystemClock())
    seen: list[tuple[datetime, datetime]] = []

    async def job(sessions: object) -> None:
        seen.append((clock.now(), clock.real_now()))

    tasks.run_scheduled(job)
    ((app_now, real_now),) = seen
    assert app_now >= sim and real_now >= sim


def test_nothing_changes_outside_the_rehearsal() -> None:
    celery = Celery("plain-test")
    celery.conf.beat_schedule = dict(PRODUCTION_SCHEDULE)
    plain = Settings(_env_file=None, statpulse_mode="normal")  # type: ignore[call-arg]
    assert not use_piloted_clock(celery, plain)
    assert celery.conf.beat_schedule == PRODUCTION_SCHEDULE
    assert isinstance(clock.get_clock(), clock.SystemClock)
    # l'application réelle du worker, configurée par défaut
    if get_settings().piloted_clock is None:
        assert worker_app.app.conf.beat_max_loop_interval in (0, None)
        for entry in worker_app.app.conf.beat_schedule.values():
            assert getattr(entry["schedule"], "nowfun", None) is None


class _FakeEngine:
    async def dispose(self) -> None:
        return None
