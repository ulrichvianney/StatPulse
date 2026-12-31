"""Worker planifié : configuration de Beat, verrou par tâche, idempotence, quota.

Jeu synthétique du moteur (aucune donnée fournisseur réelle). Les tâches reçoivent `now` pour
s'exécuter « à leur heure » sans dépendre de l'horloge du poste.
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from engine_db_support import finish_fixtures, load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_api.main import create_app
from statpulse_api.runtime import MemoryStore
from statpulse_core.models import (
    JobRun,
    LedgerDailyHash,
    LedgerEntry,
    PredictionSettlement,
)
from statpulse_core.settings import Settings
from statpulse_ingest import ledger_publication, sync
from statpulse_providers import PlanLimitError, QuotaExceeded
from statpulse_providers.github_ledger import GitHubLedgerPublisher
from statpulse_worker import scheduled
from statpulse_worker.app import (
    DEMO_SCHEDULE,
    PRODUCTION_SCHEDULE,
    RETENTION_SCHEDULE,
    WATCHDOG_SCHEDULE,
    beat_schedule,
)

DAY = datetime(2024, 11, 9, tzinfo=UTC)  # samedi : matchs synthétiques à 15, 17 et 19 h


def _settings(**values: Any) -> Settings:
    return Settings(_env_file=None, database_url=None, **values)  # type: ignore[call-arg]


def test_beat_is_enabled_only_by_configuration() -> None:
    assert beat_schedule(_settings()) == {}
    assert beat_schedule(_settings(statpulse_beat_enabled=True)) == PRODUCTION_SCHEDULE
    assert {e["task"] for e in PRODUCTION_SCHEDULE.values()} == {
        "statpulse.night_sync",
        "statpulse.day_before",
        "statpulse.near_kickoff",
        "statpulse.odds_snapshots",
        "statpulse.settle",
        "statpulse.seal",
        "statpulse.publish_hashes",
        "statpulse.send_notifications",
        "statpulse.weekly_retrain",
        "statpulse.watchdog",
        "statpulse.purge_feedback",
    }
    demo = _settings(statpulse_beat_enabled=True, statpulse_mode="demo", statpulse_demo_speed=24)
    assert beat_schedule(demo) == DEMO_SCHEDULE
    manual = _settings(statpulse_beat_enabled=True, statpulse_mode="demo")
    assert beat_schedule(manual) == DEMO_SCHEDULE  # la vitesse réelle est lue en base
    # serveur de production avant la reprise de l'historique : surveillance et purge des avis
    assert beat_schedule(_settings(statpulse_mode="production")) == {
        **WATCHDOG_SCHEDULE,
        **RETENTION_SCHEDULE,
    }
    production = _settings(statpulse_mode="production", statpulse_beat_enabled=True)
    assert beat_schedule(production) == PRODUCTION_SCHEDULE
    # démonstration sur le serveur (ADR 0020) : planning démo et surveillance, même avec
    # STATPULSE_BEAT_ENABLED=false (gardé tel quel pour la bascule vers la production)
    for enabled in (False, True):
        server_demo = _settings(
            statpulse_mode="demo", statpulse_server=True, statpulse_beat_enabled=enabled
        )
        assert beat_schedule(server_demo) == {**DEMO_SCHEDULE, **WATCHDOG_SCHEDULE}
    assert "publish-hashes" not in beat_schedule(server_demo)
    assert WATCHDOG_SCHEDULE.items() <= PRODUCTION_SCHEDULE.items()
    for schedule_ in (PRODUCTION_SCHEDULE, DEMO_SCHEDULE):  # table commune aux deux modes
        assert RETENTION_SCHEDULE.items() <= schedule_.items()


def test_tasks_are_registered() -> None:
    import statpulse_worker.tasks  # noqa: F401  (enregistre les tâches)
    from statpulse_worker.app import app

    for entry in PRODUCTION_SCHEDULE.values():
        assert entry["task"] in app.tasks


def test_cli_and_task_share_the_publication_lock() -> None:
    from statpulse_ingest import ledger_publication

    assert scheduled.lock_key("publish_hashes") == ledger_publication.LOCK_KEY


def test_season_and_deploy_rule() -> None:
    from statpulse_providers.config import api_sports_season

    assert api_sports_season(date(2025, 1, 15)) == 2024
    assert api_sports_season(date(2025, 8, 1)) == 2025
    assert api_sports_season(date(2026, 12, 27)) == 2026
    # valeurs fictives : seule la règle est testée (les vrais chiffres sont dans data/reference)
    ref = scheduled.BacktestMetrics(log_loss=1.0, calibration_gap_points=1.0, matches=1000)
    better = scheduled.BacktestMetrics(0.99, 0.9, 1100)
    assert scheduled.may_deploy(ref, better)
    assert not scheduled.may_deploy(ref, scheduled.BacktestMetrics(0.98, 1.1, 1100))
    assert not scheduled.may_deploy(ref, scheduled.BacktestMetrics(1.01, 0.9, 1100))
    assert not scheduled.may_deploy(ref, scheduled.BacktestMetrics(0.90, 0.5, 100))


async def _count(engine: AsyncEngine, model: Any) -> int:
    async with AsyncSession(engine) as session:
        return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


async def test_scheduled_jobs_are_idempotent(
    migrated: tuple[AsyncEngine, str], synth: Synthetic, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref, before=DAY)
        await load_fixtures(
            session, synth, ref, after=DAY, before=DAY + timedelta(days=1), unplayed=True
        )
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    evening = DAY - timedelta(hours=6)  # vendredi 18:00 UTC
    first = await scheduled.day_before(sessions, now=evening)
    lines = await _count(engine, LedgerEntry)
    assert first["published"] > 0 and lines == first["published"]
    second = await scheduled.day_before(sessions, now=evening + timedelta(minutes=1))
    assert second.get("published", 0) == 0 and await _count(engine, LedgerEntry) == lines

    near = DAY + timedelta(hours=14, minutes=20)  # 40 min avant les matchs de 15 h
    await scheduled.near_kickoff(sessions, now=near)
    after_recalc = await _count(engine, LedgerEntry)
    again = await scheduled.near_kickoff(sessions, now=near + timedelta(minutes=5))
    assert again.get("superseded", 0) == 0 and again.get("published_late", 0) == 0
    assert await _count(engine, LedgerEntry) == after_recalc

    night = DAY + timedelta(days=1, hours=3)

    # règlement : quota atteint pendant la resynchronisation -> on règle quand même
    async def quota(sessions: Any, provider: Any, day: date) -> None:
        raise QuotaExceeded("réserve atteinte")

    monkeypatch.setattr(sync, "sync_fixtures_by_date", quota)
    blocked = await scheduled.settle(sessions, object(), now=night)  # type: ignore[arg-type]
    assert blocked["resync"] == "paused" and blocked["settled"] == 0
    # une resynchronisation réussie il y a moins de 3 h : ce jour n'est pas relu
    resynced: list[date] = []

    async def fixtures_ok(sessions: Any, provider: Any, day: date) -> None:
        resynced.append(day)

    monkeypatch.setattr(sync, "sync_fixtures_by_date", fixtures_ok)
    await scheduled.settle(sessions, object(), now=night)  # type: ignore[arg-type]
    assert resynced == [DAY.date()]
    async with AsyncSession(engine) as session, session.begin():
        session.add(
            JobRun(
                job_name="sync_fixtures_by_date",
                status="success",
                details={"date": DAY.date().isoformat()},
            )
        )
    capped = await scheduled.settle(sessions, object(), now=night)  # type: ignore[arg-type]
    assert capped["resync_skipped"] == [DAY.date().isoformat()] and resynced == [DAY.date()]

    async with AsyncSession(engine) as session, session.begin():
        await finish_fixtures(session, synth, ref, DAY, DAY + timedelta(days=1))
    settled = await scheduled.settle(sessions, None, now=night)
    assert settled["settled"] > 0
    assert (await scheduled.settle(sessions, None, now=night))["settled"] == 0
    assert await _count(engine, PredictionSettlement) == settled["settled"]

    sealed_at = DAY + timedelta(days=1, minutes=5)
    assert (await scheduled.seal(sessions, now=sealed_at))["sealed"] >= 1
    assert (await scheduled.seal(sessions, now=sealed_at))["sealed"] == 0
    days = await _count(engine, LedgerDailyHash)

    # copie publique des jours scellés : une fois, puis rien à refaire
    files: dict[str, bytes] = {}

    def github(request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/contents/", 1)[1]
        if request.method == "GET":
            if path not in files:
                return httpx.Response(404)
            return httpx.Response(200, json={"content": base64.b64encode(files[path]).decode()})
        files[path] = base64.b64decode(json.loads(request.content)["content"])
        return httpx.Response(201, json={"commit": {"sha": "abc"}})

    publisher = GitHubLedgerPublisher(
        "org/statpulse-ledger", "t", transport=httpx.MockTransport(github)
    )
    assert (await scheduled.publish_hashes(sessions, None)) == {"status": "disabled"}
    # un contenu différent déjà publié : alerte, jamais d'écriture
    async with AsyncSession(engine) as session:
        oldest = (await ledger_publication.pending(session))[0].day
    first_path = ledger_publication.day_path(oldest)
    files[first_path] = b"{}"
    conflict = await scheduled.publish_hashes(sessions, publisher)
    assert files[first_path] == b"{}" and conflict.get("error")
    del files[first_path]
    done = await scheduled.publish_hashes(sessions, publisher)
    assert done["published"] == days == len(files)
    assert (await scheduled.publish_hashes(sessions, publisher))["days"] == 0
    doc = json.loads(next(iter(files.values())))
    async with AsyncSession(engine) as session:
        sealed = await session.get(LedgerDailyHash, date.fromisoformat(doc["day"]))
    assert sealed is not None and doc["last_hash"] == sealed.last_hash
    # l'API montre la copie publique du jour, identique au hash en base
    app = create_app(engine=engine, mode="normal", settings=_settings(), store=MemoryStore())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client,
    ):
        body = (await client.get(f"/v1/ledger/days/{doc['day']}")).json()["data"]
    assert body["published"]["commit_sha"] == "abc"
    await publisher.aclose()

    async with AsyncSession(engine) as session:
        runs = (await session.execute(select(JobRun.job_name, JobRun.status))).all()
    runs = [r for r in runs if r[0] != "publish_hashes" or r[1] != "failed"]
    assert any(name == "publish_hashes" for name, _ in runs)
    async with AsyncSession(engine) as session:
        failed = (
            (
                await session.execute(
                    select(JobRun.status).where(JobRun.job_name == "publish_hashes")
                )
            )
            .scalars()
            .all()
        )
    assert "failed" in failed
    assert {name for name, _ in runs} >= {"day_before", "near_kickoff", "settle", "seal"}
    assert all(status == "success" for _, status in runs)  # quota de resync : settle réussi
    assert days >= 1


async def test_lock_skips_a_concurrent_run(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with scheduled.task_lock(sessions, "seal") as got:
        assert got
        busy = await scheduled.seal(sessions, now=DAY)
    assert busy == {"skipped": "déjà en cours"}
    assert await _count(engine, JobRun) == 0  # rien n'a tourné
    assert "sealed" in await scheduled.seal(sessions, now=DAY)  # verrou relâché


async def test_quota_pauses_and_plan_limits_are_noted(
    migrated: tuple[AsyncEngine, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    calls: list[str] = []

    async def fixtures_ok(sessions: Any, provider: Any, day: date) -> dict[str, Any]:
        calls.append(f"fixtures:{day}")
        return {}

    async def injuries_refused(
        sessions: Any, provider: Any, comp: int, season: int, max_age: timedelta
    ) -> None:
        assert max_age == scheduled.NIGHT_MAX_AGE
        calls.append(f"injuries:{comp}")
        raise PlanLimitError("Plan gratuit : saisons 2022 à 2024 seulement")

    monkeypatch.setattr(sync, "sync_fixtures_by_date", fixtures_ok)
    monkeypatch.setattr(sync, "sync_injuries", injuries_refused)
    done = await scheduled.night_sync(sessions, None, now=datetime(2026, 12, 26, 3, tzinfo=UTC))  # type: ignore[arg-type]
    assert len(calls) == 3 + 7 and len(done["errors"]) == 7

    async def quota(sessions: Any, provider: Any, day: date) -> None:
        raise QuotaExceeded("réserve atteinte")

    monkeypatch.setattr(sync, "sync_fixtures_by_date", quota)
    paused = await scheduled.night_sync(sessions, None, now=DAY)  # type: ignore[arg-type]
    assert paused["status"] == "paused"
    async with AsyncSession(engine) as session:
        statuses = list(
            (await session.execute(select(JobRun.status).order_by(JobRun.id))).scalars()
        )
    assert statuses == ["success", "paused"]


async def test_night_sync_fails_when_every_provider_call_fails(
    migrated: tuple[AsyncEngine, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Clé API refusée ou compte suspendu : la tâche est en échec (la surveillance alerte)."""
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def refused(*args: Any, **kwargs: Any) -> None:
        raise PlanLimitError("clé API refusée")

    monkeypatch.setattr(sync, "sync_fixtures_by_date", refused)
    monkeypatch.setattr(sync, "sync_injuries", refused)
    failed = await scheduled.night_sync(sessions, None, now=datetime(2026, 12, 26, 3, tzinfo=UTC))  # type: ignore[arg-type]
    assert failed["status"] == "failed"
    assert failed["error"].startswith("10 appel(s) fournisseur sur 10 en erreur : fixtures:")
    async with AsyncSession(engine) as session:
        run = (await session.execute(select(JobRun))).scalar_one()
    assert run.status == "failed" and (run.details or {}).get("error") == failed["error"]


def test_worker_stops_on_a_base_of_the_other_role(monkeypatch: pytest.MonkeyPatch) -> None:
    """Worker du serveur (ADR 0020) : base de l'autre rôle, arrêt avant les processus et Beat
    (SystemExit, que les signaux de Celery ne rattrapent pas) ; hors serveur, rien n'est lu."""
    from celery.signals import worker_init

    from statpulse_core import server_role
    from statpulse_worker import tasks

    seen: list[str | None] = []

    async def wrong_base(engine: object, role: str | None) -> None:
        seen.append(role)
        raise server_role.RoleError("cette base est celle de la production")

    monkeypatch.setattr(server_role, "ensure", wrong_base)
    tasks.check_server_role(_settings())  # hors serveur : aucune vérification
    assert seen == []
    demo = Settings(  # type: ignore[call-arg]
        _env_file=None,
        statpulse_mode="demo",
        statpulse_server=True,
        database_url="postgresql+asyncpg://u:p@127.0.0.1:1/x",
    )
    monkeypatch.setattr(tasks, "get_settings", lambda: demo)
    with pytest.raises(SystemExit):
        worker_init.send(sender=None)
    assert seen == ["demo"]
