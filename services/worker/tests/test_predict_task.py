"""Tâche Celery `predict_upcoming` : enregistrée, Beat désactivé, trace dans job_runs."""

import csv
from datetime import UTC, datetime, timedelta

import pytest
from engine_db_support import aware, load_fixtures, load_reference
from engine_support import FIXTURES, Synthetic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core.models import JobRun, Prediction
from statpulse_worker.app import app
from statpulse_worker.tasks import predict_upcoming_job

AS_OF = datetime(2024, 11, 4, tzinfo=UTC)


@pytest.fixture(scope="module")
def synth() -> Synthetic:
    with (FIXTURES / "synthetic_matches.csv").open(encoding="utf-8", newline="") as f:
        return Synthetic(list(csv.DictReader(f)))


def test_task_is_registered_and_beat_stays_disabled() -> None:
    assert "statpulse.predict_upcoming" in app.tasks
    assert app.conf.beat_schedule == {}


async def test_job_publishes_provisional_predictions_and_is_traced(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    week = [r for r in synth.rows if AS_OF <= aware(r["kickoff"]) < AS_OF + timedelta(days=7)]
    one = int(next(r for r in week if r["competition"] == "SYN1")["match_id"])
    day = aware(next(r for r in week if int(r["match_id"]) == one)["kickoff"]).date()
    async with sessions() as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref, before=AS_OF)
        await load_fixtures(session, synth, ref, match_ids={one}, unplayed=True)

    counts = await predict_upcoming_job(sessions, day, now=AS_OF)
    assert counts["published"] == 1 and counts["errors"] == []
    again = await predict_upcoming_job(sessions, day, now=AS_OF + timedelta(hours=1))
    assert again["published"] == 0 and again["skipped_existing"] == 1

    async with AsyncSession(engine) as session:
        runs = (await session.execute(select(JobRun).order_by(JobRun.id))).scalars().all()
        assert [r.status for r in runs] == ["success", "success"]
        assert runs[0].job_name == "predict_upcoming"
        assert runs[0].details is not None and runs[0].details["published"] == 1
        predictions = (await session.execute(select(Prediction))).scalars().all()
        assert [p.status for p in predictions] == ["provisional"]
