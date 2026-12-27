"""Worker avec le plan Pro (ADR 0016) : détail des matchs la nuit, compositions avant le coup
d'envoi, relevés de cotes, plan lu sur le compte, fournisseur muet ou injoignable.

Jeu synthétique du moteur (aucune donnée fournisseur réelle) ; les appels au fournisseur sont
remplacés : seul le plan du compte simulé compte ici.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from engine_db_support import Loaded, finish_fixtures, load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core.models import Fixture, JobRun, Lineup, OddsSnapshot, Player, Prediction
from statpulse_core.settings import Settings
from statpulse_ingest import sync
from statpulse_providers import NetworkFailure, Plan, PlanLimitError, ProviderError, QuotaExceeded
from statpulse_providers.config import API_SPORTS_COMPETITIONS
from statpulse_worker import scheduled, tasks

DAY = datetime(2024, 11, 9, tzinfo=UTC)  # samedi : matchs synthétiques à 15, 17 et 19 h
NIGHT = datetime(2026, 12, 27, 3, tzinfo=UTC)


class Account:
    """Fournisseur simulé : seul son plan est lu (les appels sont remplacés)."""

    def __init__(self, plan: Plan) -> None:
        self.plan = plan


PRO: Any = Account(Plan.PRO)
FREE: Any = Account(Plan.FREE)


def _settings(**values: Any) -> Settings:
    return Settings(_env_file=None, database_url=None, **values)  # type: ignore[call-arg]


async def _saturday(engine: AsyncEngine, synth: Synthetic) -> Loaded:
    """Historique joué avant le samedi, matchs du samedi à venir."""
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref, before=DAY)
        await load_fixtures(
            session, synth, ref, after=DAY, before=DAY + timedelta(days=1), unplayed=True
        )
    return ref


async def _kicking_off(engine: AsyncEngine, hour: int) -> list[int]:
    async with AsyncSession(engine) as session:
        return sorted(
            int(i)
            for i in (
                await session.execute(
                    select(Fixture.api_sports_id).where(
                        Fixture.kickoff_at == DAY + timedelta(hours=hour)
                    )
                )
            ).scalars()
        )


async def _last_run(engine: AsyncEngine, name: str) -> JobRun:
    async with AsyncSession(engine) as session:
        return (
            await session.execute(
                select(JobRun).where(JobRun.job_name == name).order_by(JobRun.id.desc()).limit(1)
            )
        ).scalar_one()


async def _lineups_of(engine: AsyncEngine, api_id: int, at: datetime) -> None:
    """Compositions des deux équipes de ce match, lues à `at`."""
    async with AsyncSession(engine) as session, session.begin():
        fixture = (
            await session.execute(select(Fixture).where(Fixture.api_sports_id == api_id))
        ).scalar_one()
        for team_id in (fixture.home_team_id, fixture.away_team_id):
            player = Player(name=f"Titulaire {team_id}", position="Goalkeeper")
            session.add(player)
            await session.flush()
            session.add(
                Lineup(
                    fixture_id=fixture.id,
                    team_id=team_id,
                    player_id=player.id,
                    is_starter=True,
                    fetched_at=at,
                )
            )


async def _lineups_known(engine: AsyncEngine) -> dict[int, bool]:
    """`data_quality.lineups_known` des pronostics publiés, par id API-Sports du match."""
    async with AsyncSession(engine) as session:
        rows = (
            await session.execute(
                select(Fixture.api_sports_id, Prediction.output).join(
                    Fixture, Fixture.id == Prediction.fixture_id
                )
            )
        ).all()
    return {
        int(api_id): bool(output["prediction"]["data_quality"]["lineups_known"])
        for api_id, output in rows
    }


# --------------------------------------------------------------------------- nuit


async def test_night_sync_reads_details_after_the_fixtures_on_the_pro_plan_only(
    migrated: tuple[AsyncEngine, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    calls: list[str] = []

    async def fixtures_ok(sessions: Any, provider: Any, day: Any) -> dict[str, Any]:
        calls.append("fixtures")
        return {}

    async def injuries_ok(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append("injuries")
        return {}

    async def details_ok(sessions: Any, provider: Any, comp: int, season: int) -> dict[str, Any]:
        calls.append(f"details:{comp}/{season}")
        return {}

    ages: list[timedelta] = []

    async def player_stats_ok(
        sessions: Any, provider: Any, comp: int, season: int, *, max_age: timedelta
    ) -> dict[str, Any]:
        calls.append(f"player_stats:{comp}/{season}")
        ages.append(max_age)
        return {}

    monkeypatch.setattr(sync, "sync_fixtures_by_date", fixtures_ok)
    monkeypatch.setattr(sync, "sync_injuries", injuries_ok)
    monkeypatch.setattr(sync, "sync_fixture_details", details_ok)
    monkeypatch.setattr(sync, "sync_player_stats", player_stats_ok)
    comps = [c.api_sports_id for c in API_SPORTS_COMPETITIONS]

    await scheduled.night_sync(sessions, FREE, now=NIGHT)
    assert calls == ["fixtures"] * 3 + ["injuries"] * 7  # plan gratuit : pas de détail

    calls.clear()
    done = await scheduled.night_sync(sessions, PRO, now=NIGHT)
    # les matchs de la veille passent d'abord à « terminé », puis leur détail est lu
    assert calls[:10] == ["fixtures"] * 3 + ["injuries"] * 7
    assert calls[10:17] == [f"details:{c}/2026" for c in comps]
    # stats joueurs de 2025-26 (importance des absents) : une réponse lue avant le 1er juillet
    # 2026, fin de la saison, est redemandée ; une réponse plus récente reste en cache
    assert calls[17:] == [f"player_stats:{c}/2025" for c in comps]
    assert set(ages) == {NIGHT - datetime(2026, 7, 1, tzinfo=UTC)}
    assert done["details:39/2026"] == "ok"

    calls.clear()
    july = datetime(2027, 7, 3, 3, tzinfo=UTC)  # la saison 2026-27 vient de finir
    await scheduled.night_sync(sessions, PRO, now=july)
    assert [c for c in calls if c.startswith("details:")] == [
        *(f"details:{c}/2026" for c in comps),  # un match du 30 juin est encore détaillé
        *(f"details:{c}/2027" for c in comps),
    ]
    assert [c for c in calls if c.startswith("player_stats:")] == [
        f"player_stats:{c}/2026" for c in comps
    ]
    assert ages[-1] == timedelta(days=2, hours=3)

    async def refused(*args: Any, **kwargs: Any) -> None:
        raise PlanLimitError("clé API refusée")

    monkeypatch.setattr(sync, "sync_fixtures_by_date", refused)
    monkeypatch.setattr(sync, "sync_injuries", refused)
    calls.clear()
    failed = await scheduled.night_sync(sessions, PRO, now=NIGHT)
    assert failed["status"] == "failed" and calls == []  # clé refusée : le détail n'est pas tenté


# --------------------------------------------------------------------------- compositions


async def test_lineups_are_read_before_the_recalculation_until_both_teams_have_one(
    migrated: tuple[AsyncEngine, str], synth: Synthetic, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _ = migrated
    await _saturday(engine, synth)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    near = DAY + timedelta(hours=14, minutes=20)  # 40 min avant les matchs de 15 h
    at_three = await _kicking_off(engine, 15)
    assert len(at_three) >= 2  # le jeu synthétique a plusieurs matchs à 15 h
    asked: list[list[int]] = []

    async def fetch(
        sessions: Any, provider: Any, api_ids: list[int], counts: Counter[str], **kw: Any
    ) -> None:
        assert kw["max_age"] == scheduled.LINEUPS_MAX_AGE  # relu à chaque passage
        asked.append(list(api_ids))
        counts["fixtures"] += len(api_ids)  # comme le vrai détail, qui relit d'abord les matchs
        counts["details"] += len(api_ids)
        if len(asked) == 1:  # premier passage : les compositions du premier match sont parues
            await _lineups_of(engine, api_ids[0], at=near - timedelta(minutes=1))

    monkeypatch.setattr(sync, "fetch_details", fetch)
    done = await scheduled.near_kickoff(sessions, PRO, now=near)
    # les matchs de 17 h, à plus d'une heure, ne sont pas demandés
    assert asked == [at_three]
    # le nombre demandé n'est pas écrasé par les compteurs du détail
    assert done["lineups"] == {
        "requested": len(at_three),
        "fixtures": len(at_three),
        "details": len(at_three),
    }
    # le recalcul qui suit les voit : publiés à H-45 (pas de pronostic J-1 ici), les pronostics
    # disent les compositions connues pour ce match seulement
    assert done["published_late"] == len(at_three)
    assert await _lineups_known(engine) == {api_id: api_id == at_three[0] for api_id in at_three}

    again = await scheduled.near_kickoff(sessions, PRO, now=near + timedelta(minutes=5))
    assert asked[-1] == at_three[1:]  # les deux compositions connues : plus redemandé
    # les compositions ne changent pas les probabilités : rien de republié
    assert again["unchanged"] == len(at_three) and "superseded" not in again

    async def quota(*args: Any, **kwargs: Any) -> None:
        raise QuotaExceeded("réserve atteinte")

    monkeypatch.setattr(sync, "fetch_details", quota)
    paused = await scheduled.near_kickoff(sessions, PRO, now=near + timedelta(minutes=10))
    assert paused["lineups_status"] == "paused" and paused["unchanged"] == len(at_three)
    assert (await _last_run(engine, "near_kickoff")).status == "success"  # recalcul fait

    async def down(*args: Any, **kwargs: Any) -> None:
        raise ProviderError("fournisseur injoignable")

    monkeypatch.setattr(sync, "fetch_details", down)
    noted = await scheduled.near_kickoff(sessions, PRO, now=near + timedelta(minutes=15))
    assert (noted["lineups_status"], noted["lineups_error"]) == ("error", "fournisseur injoignable")
    assert noted["unchanged"] == len(at_three)
    assert (await _last_run(engine, "near_kickoff")).status == "success"

    monkeypatch.setattr(sync, "fetch_details", fetch)
    asked.clear()
    await scheduled.near_kickoff(sessions, FREE, now=near)
    await scheduled.near_kickoff(sessions, now=near)
    assert asked == []  # plan gratuit ou pas de fournisseur : recalcul seul


async def test_recalculation_does_not_wait_for_a_silent_or_unreadable_provider(
    migrated: tuple[AsyncEngine, str], synth: Synthetic, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _ = migrated
    await _saturday(engine, synth)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    near = DAY + timedelta(hours=14, minutes=20)
    at_three = await _kicking_off(engine, 15)

    async def silent(*args: Any, **kwargs: Any) -> None:
        await asyncio.sleep(60)  # API-Sports ne répond plus

    monkeypatch.setattr(sync, "fetch_details", silent)
    monkeypatch.setattr(scheduled, "LINEUPS_BUDGET", 0.2)
    done = await scheduled.near_kickoff(sessions, PRO, now=near)
    assert done["lineups_status"] == "timeout"
    assert done["published_late"] == len(at_three)  # le recalcul s'est fait quand même
    assert (await _last_run(engine, "near_kickoff")).status == "success"

    class Unreadable:
        """/status injoignable : le plan ne peut pas être lu."""

        plan = Plan.PRO

        async def refresh_status(self) -> None:
            raise NetworkFailure("api_sports /status : connexion coupée 1 fois")

    provider: Any = Unreadable()
    noted = await scheduled.near_kickoff(
        sessions, provider, now=near + timedelta(minutes=5), refresh_plan=True
    )
    assert noted["lineups_status"] == "error" and noted["unchanged"] == len(at_three)

    async def malformed(*args: Any, **kwargs: Any) -> None:
        raise KeyError("fixture")  # réponse de forme inattendue

    monkeypatch.setattr(sync, "fetch_details", malformed)
    odd = await scheduled.near_kickoff(sessions, PRO, now=near + timedelta(minutes=10))
    assert (odd["lineups_status"], odd["lineups_error"]) == ("error", "KeyError: 'fixture'")
    assert odd["unchanged"] == len(at_three)  # le recalcul s'est fait quand même
    assert (await _last_run(engine, "near_kickoff")).status == "success"


# --------------------------------------------------------------------------- règlement


async def test_settlement_does_not_wait_for_a_silent_provider(
    migrated: tuple[AsyncEngine, str], synth: Synthetic, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _ = migrated
    ref = await _saturday(engine, synth)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    assert (await scheduled.day_before(sessions, now=DAY - timedelta(hours=6)))["published"]
    async with AsyncSession(engine) as session, session.begin():
        # matchs de 15 et 17 h terminés ; ceux de 19 h attendent leur résultat
        await finish_fixtures(session, synth, ref, DAY, DAY + timedelta(hours=18))
    resynced: list[date] = []

    async def silent(sessions: Any, provider: Any, day: date) -> None:
        resynced.append(day)
        await asyncio.sleep(60)  # API-Sports ne répond plus

    monkeypatch.setattr(sync, "sync_fixtures_by_date", silent)
    monkeypatch.setattr(scheduled, "RESYNC_BUDGET", 0.2)
    done = await scheduled.settle(sessions, PRO, now=DAY + timedelta(days=1, hours=3))
    assert resynced == [DAY.date()]
    assert done["resync"] == "timeout" and done["settled"] > 0  # réglés quand même
    assert (await _last_run(engine, "settle")).status == "success"

    async def deadlocked(sessions: Any, provider: Any, day: date) -> None:
        raise RuntimeError("deadlock detected")  # interblocage avec une autre tâche

    monkeypatch.setattr(sync, "sync_fixtures_by_date", deadlocked)
    again = await scheduled.settle(sessions, PRO, now=DAY + timedelta(days=1, hours=6, minutes=15))
    assert (again["resync"], again["resync_error"]) == ("error", "RuntimeError: deadlock detected")
    assert (await _last_run(engine, "settle")).status == "success"  # règlement fait quand même


# --------------------------------------------------------------------------- cotes


async def test_odds_are_taken_at_the_day_before_slot_then_in_the_last_quarter_hour(
    migrated: tuple[AsyncEngine, str], synth: Synthetic, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _ = migrated
    await _saturday(engine, synth)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    taken: list[tuple[list[int], timedelta]] = []
    at = DAY

    async def snapshot(
        sessions: Any, provider: Any, api_ids: list[int], *, max_age: timedelta
    ) -> dict[str, Any]:
        taken.append((list(api_ids), max_age))
        async with AsyncSession(engine) as session, session.begin():
            for api_id in api_ids:
                fixture_id = await session.scalar(
                    select(Fixture.id).where(Fixture.api_sports_id == api_id)
                )
                session.add(
                    OddsSnapshot(
                        fixture_id=fixture_id,
                        bookmaker="Cote synthétique",
                        market="1x2",
                        outcome="home",
                        odd=Decimal("2.10"),
                        captured_at=at,
                    )
                )
        return {"read": len(api_ids), "received": len(api_ids)}

    monkeypatch.setattr(sync, "snapshot_odds", snapshot)
    at_three, at_five, at_seven = [await _kicking_off(engine, h) for h in (15, 17, 19)]
    saturday = sorted([*at_three, *at_five, *at_seven])
    async with AsyncSession(engine) as session:
        upcoming = sorted(
            int(i)
            for i in (
                await session.execute(select(Fixture.api_sports_id).where(Fixture.status == "NS"))
            ).scalars()
        )
    assert upcoming == saturday  # tous les matchs à venir sont le samedi à 15, 17 ou 19 h

    at = DAY - timedelta(hours=6, minutes=15)  # vendredi 17:45 UTC : avant le créneau J-1
    early = await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert (early["opening"], early["closing"]) == (0, 0) and taken == []

    at = DAY - timedelta(hours=6)  # vendredi 18:00 UTC : créneau des pronostics J-1
    first = await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert (first["opening"], first["closing"]) == (len(saturday), 0)
    assert first["odds:opening"] == {"read": len(saturday), "received": len(saturday)}
    assert [(sorted(ids), age) for ids, age in taken] == [
        (saturday, scheduled.ODDS_OPENING_MAX_AGE)
    ]

    at = DAY + timedelta(hours=14, minutes=30)  # 30 min avant les matchs de 15 h : trop tôt
    quiet = await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert (quiet["opening"], quiet["closing"]) == (0, 0) and len(taken) == 1

    at = DAY + timedelta(hours=14, minutes=45)  # passage de Beat dans le dernier quart d'heure
    await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert taken[-1] == (at_three, scheduled.ODDS_CLOSING_MAX_AGE)
    at = DAY + timedelta(hours=14, minutes=50)  # passage en retard : clôture déjà relevée
    late = await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert (late["opening"], late["closing"]) == (0, 0) and len(taken) == 2

    # un match du jour sans relevé (ajouté au calendrier après le créneau J-1) : rattrapé
    async with AsyncSession(engine) as session, session.begin():
        ids = select(Fixture.id).where(Fixture.api_sports_id.in_(at_seven))
        await session.execute(delete(OddsSnapshot).where(OddsSnapshot.fixture_id.in_(ids)))
    at = DAY + timedelta(hours=15)
    caught = await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert (caught["opening"], caught["closing"]) == (len(at_seven), 0)
    assert taken[-1] == (at_seven, scheduled.ODDS_OPENING_MAX_AGE)

    skipped = await scheduled.odds_snapshots(sessions, FREE, now=at)
    assert skipped["status"] == "skipped" and len(taken) == 3
    assert (await _last_run(engine, "odds_snapshots")).status == "skipped"  # pas une panne

    async def broken(
        sessions: Any, provider: Any, api_ids: list[int], *, max_age: timedelta
    ) -> dict[str, Any]:
        return {"errors": len(api_ids), "error": f"{api_ids[0]}: HTTP 500"}

    monkeypatch.setattr(sync, "snapshot_odds", broken)
    at = DAY + timedelta(hours=16, minutes=45)  # clôture des matchs de 17 h, tous en erreur
    failed = await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert failed["status"] == "failed"
    assert failed["error"] == (
        f"{len(at_five)} relevé(s) de cotes sur {len(at_five)} en erreur, aucune réponse reçue"
        " du fournisseur"
    )
    assert (await _last_run(engine, "odds_snapshots")).status == "failed"  # la surveillance alerte

    async def cached_then_broken(
        sessions: Any, provider: Any, api_ids: list[int], *, max_age: timedelta
    ) -> dict[str, Any]:
        # un relevé repris du cache (réponse de moins de 10 min), l'autre en erreur
        return {"read": 1, "cached": 1, "errors": 1, "error": f"{api_ids[0]}: HTTP 500"}

    monkeypatch.setattr(sync, "snapshot_odds", cached_then_broken)
    at = DAY + timedelta(hours=18, minutes=45)  # clôture des matchs de 19 h
    hidden = await scheduled.odds_snapshots(sessions, PRO, now=at)
    # le cache ne prouve pas que le fournisseur répond : la panne alerte quand même
    assert hidden["status"] == "failed"
    assert hidden["error"] == (
        "1 relevé(s) de cotes sur 2 en erreur, aucune réponse reçue du fournisseur"
    )

    async def partly_broken(
        sessions: Any, provider: Any, api_ids: list[int], *, max_age: timedelta
    ) -> dict[str, Any]:
        return {"read": 1, "received": 1, "errors": 1, "error": f"{api_ids[0]}: HTTP 500"}

    monkeypatch.setattr(sync, "snapshot_odds", partly_broken)
    at = DAY + timedelta(hours=18, minutes=50)  # clôture toujours due : rien n'a été écrit
    partial = await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert partial["odds:closing"]["errors"] == 1
    # le fournisseur a répondu au moins une fois : erreur isolée, notée sans alerte
    assert (await _last_run(engine, "odds_snapshots")).status == "success"


async def test_odds_quota_pauses_the_task(
    migrated: tuple[AsyncEngine, str], synth: Synthetic, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _ = migrated
    await _saturday(engine, synth)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def quota(*args: Any, **kwargs: Any) -> None:
        raise QuotaExceeded("réserve atteinte")

    monkeypatch.setattr(sync, "snapshot_odds", quota)
    paused = await scheduled.odds_snapshots(sessions, PRO, now=DAY - timedelta(hours=6))
    assert paused["status"] == "paused"
    assert (await _last_run(engine, "odds_snapshots")).status == "paused"


# --------------------------------------------------------------------------- plan et clé


async def test_plan_is_read_on_the_account_and_kept_when_status_is_unreadable() -> None:
    class Status:
        def __init__(self, fail: bool) -> None:
            self.plan = Plan.FREE
            self.fail = fail

        async def refresh_status(self) -> None:
            if self.fail:
                raise ProviderError("réseau")
            self.plan = Plan.PRO

    readable: Any = Status(fail=False)
    unreadable: Any = Status(fail=True)
    await tasks.read_plan(readable)
    await tasks.read_plan(unreadable)
    assert readable.plan is Plan.PRO and unreadable.plan is Plan.FREE


async def test_quick_runtime_has_short_requests_and_leaves_the_plan_to_the_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recalcul H-45, règlement et rattrapage : fournisseur « rapide », plan jamais lu avant la
    tâche (le recalcul le lit dans son temps borné ; le règlement et le rattrapage s'en passent)."""
    built: list[dict[str, Any]] = []
    plans_read: list[Any] = []

    class Closable:
        async def aclose(self) -> None:
            return None

        async def dispose(self) -> None:
            return None

    def build(settings: Any, sessions: Any, **kw: Any) -> Any:
        built.append(kw)
        return Closable()

    async def read_plan(provider: Any) -> None:
        plans_read.append(provider)

    monkeypatch.setattr(tasks, "create_engine", lambda mode: Closable())
    monkeypatch.setattr(tasks, "create_session_factory", lambda engine: "sessions")
    monkeypatch.setattr(tasks, "get_settings", lambda: "settings")
    monkeypatch.setattr(tasks, "build_api_sports", build)
    monkeypatch.setattr(tasks, "read_plan", read_plan)
    async with tasks.runtime(quick=True):
        pass
    assert built == [{"timeout": tasks.QUICK_TIMEOUT, "retry_waits": ()}] and plans_read == []
    async with tasks.runtime():
        pass
    assert built[-1] == {} and len(plans_read) == 1


def test_recalculation_does_not_need_the_api_key() -> None:
    # explicite : les variables d'environnement du poste comptent aussi pour Settings
    assert not tasks.has_api_key(_settings(api_sports_key=None))
    assert not tasks.has_api_key(_settings(api_sports_key="  "))
    assert tasks.has_api_key(_settings(api_sports_key="cle-de-test"))


def test_kickoff_settlement_and_catch_up_tasks_never_wait_for_the_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Câblage Celery : recalcul H-45, règlement et rattrapage prennent le fournisseur rapide
    (le recalcul relit le plan lui-même) ; sans clé API, ils tournent sans fournisseur."""
    runs: list[tuple[str, bool]] = []
    called: list[tuple[str, Any, dict[str, Any]]] = []

    def fake_run(job: Any, *, quick: bool = False) -> Any:
        runs.append(("run", quick))
        return asyncio.run(job("sessions", PRO))

    def fake_run_scheduled(job: Any) -> Any:
        runs.append(("run_scheduled", False))
        return asyncio.run(job("sessions"))

    def record(name: str) -> Any:
        async def job(sessions: Any, provider: Any = None, **kw: Any) -> dict[str, Any]:
            called.append((name, provider, kw))
            return {"ok": name}

        return job

    monkeypatch.setattr(tasks, "run", fake_run)
    monkeypatch.setattr(tasks, "run_scheduled", fake_run_scheduled)
    for name in ("near_kickoff", "settle", "catch_up"):
        monkeypatch.setattr(scheduled, name, record(name))

    monkeypatch.setattr(tasks, "get_settings", lambda: _settings(api_sports_key="cle-de-test"))
    assert [tasks.near_kickoff(), tasks.settle(), tasks.catch_up()] == [
        {"ok": "near_kickoff"},
        {"ok": "settle"},
        {"ok": "catch_up"},
    ]
    assert runs == [("run", True)] * 3
    assert called == [
        ("near_kickoff", PRO, {"refresh_plan": True}),
        ("settle", PRO, {}),
        ("catch_up", PRO, {}),
    ]

    runs.clear()
    called.clear()
    monkeypatch.setattr(tasks, "get_settings", lambda: _settings(api_sports_key=None))
    tasks.near_kickoff()
    tasks.settle()
    tasks.catch_up()
    # sans clé, le fournisseur n'est jamais construit : rien ne lève avant le travail en base
    assert runs == [("run_scheduled", False)] * 3
    assert [(name, provider) for name, provider, _ in called] == [
        ("near_kickoff", None),
        ("settle", None),
        ("catch_up", None),
    ]
