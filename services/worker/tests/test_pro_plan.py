"""Worker avec le plan Pro (ADR 0016) : détail des matchs la nuit, compositions avant le coup
d'envoi, relevés de cotes, plan lu sur le compte.

Jeu synthétique du moteur (aucune donnée fournisseur réelle) ; les appels au fournisseur sont
remplacés : seul le plan du compte simulé compte ici.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from engine_db_support import load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core.models import Fixture, JobRun, Lineup, OddsSnapshot, Player
from statpulse_core.settings import Settings
from statpulse_ingest import sync
from statpulse_providers import Plan, PlanLimitError, ProviderError, QuotaExceeded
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


async def _saturday(engine: AsyncEngine, synth: Synthetic) -> None:
    """Historique joué avant le samedi, matchs du samedi à venir."""
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref, before=DAY)
        await load_fixtures(
            session, synth, ref, after=DAY, before=DAY + timedelta(days=1), unplayed=True
        )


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
    asked: list[list[int]] = []

    async def fetch(
        sessions: Any, provider: Any, api_ids: list[int], counts: Counter[str], **kw: Any
    ) -> None:
        assert kw["max_age"] == scheduled.LINEUPS_MAX_AGE  # relu à chaque passage
        asked.append(list(api_ids))
        counts["details"] += len(api_ids)

    monkeypatch.setattr(sync, "fetch_details", fetch)
    near = DAY + timedelta(hours=14, minutes=20)  # 40 min avant les matchs de 15 h
    at_three = await _kicking_off(engine, 15)
    assert at_three  # le jeu synthétique a des matchs à 15 h

    done = await scheduled.near_kickoff(sessions, PRO, now=near)
    # les matchs de 17 h, à plus d'une heure, ne sont pas demandés
    assert asked == [at_three]
    assert done["lineups"] == {"fixtures": len(at_three), "details": len(at_three)}

    async with AsyncSession(engine) as session, session.begin():
        first = (
            await session.execute(select(Fixture).where(Fixture.api_sports_id == at_three[0]))
        ).scalar_one()
        for team_id in (first.home_team_id, first.away_team_id):
            player = Player(name=f"Titulaire {team_id}", position="Goalkeeper")
            session.add(player)
            await session.flush()
            session.add(
                Lineup(
                    fixture_id=first.id,
                    team_id=team_id,
                    player_id=player.id,
                    is_starter=True,
                    fetched_at=near,
                )
            )
    await scheduled.near_kickoff(sessions, PRO, now=near + timedelta(minutes=5))
    assert asked[-1] == at_three[1:]  # les deux compositions connues : plus redemandé

    async def quota(*args: Any, **kwargs: Any) -> None:
        raise QuotaExceeded("réserve atteinte")

    monkeypatch.setattr(sync, "fetch_details", quota)
    paused = await scheduled.near_kickoff(sessions, PRO, now=near + timedelta(minutes=10))
    assert paused["lineups_status"] == "paused"
    assert (await _last_run(engine, "near_kickoff")).status == "success"  # recalcul fait

    async def down(*args: Any, **kwargs: Any) -> None:
        raise ProviderError("fournisseur injoignable")

    monkeypatch.setattr(sync, "fetch_details", down)
    noted = await scheduled.near_kickoff(sessions, PRO, now=near + timedelta(minutes=15))
    assert (noted["lineups_status"], noted["lineups_error"]) == ("error", "fournisseur injoignable")
    assert (await _last_run(engine, "near_kickoff")).status == "success"

    monkeypatch.setattr(sync, "fetch_details", fetch)
    asked.clear()
    await scheduled.near_kickoff(sessions, FREE, now=near)
    await scheduled.near_kickoff(sessions, now=near)
    assert asked == []  # plan gratuit ou pas de fournisseur : recalcul seul


# --------------------------------------------------------------------------- cotes


async def test_odds_are_taken_the_day_before_then_within_the_last_hour(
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
        return {"requested": len(api_ids)}

    monkeypatch.setattr(sync, "snapshot_odds", snapshot)
    saturday = sorted(
        [
            *await _kicking_off(engine, 15),
            *await _kicking_off(engine, 17),
            *await _kicking_off(engine, 19),
        ]
    )
    async with AsyncSession(engine) as session:
        upcoming = sorted(
            int(i)
            for i in (
                await session.execute(select(Fixture.api_sports_id).where(Fixture.status == "NS"))
            ).scalars()
        )
    assert upcoming == saturday  # tous les matchs à venir sont le samedi à 15, 17 ou 19 h

    at = DAY - timedelta(hours=6)  # vendredi 18:00 UTC : la veille
    first = await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert (first["opening"], first["closing"]) == (len(saturday), 0)
    assert [(sorted(ids), age) for ids, age in taken] == [
        (saturday, scheduled.ODDS_OPENING_MAX_AGE)
    ]

    at = DAY + timedelta(hours=14, minutes=10)  # 50 min avant les matchs de 15 h
    await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert taken[-1] == (await _kicking_off(engine, 15), scheduled.ODDS_CLOSING_MAX_AGE)

    at = DAY + timedelta(hours=14, minutes=25)
    quiet = await scheduled.odds_snapshots(sessions, PRO, now=at)
    assert (quiet["opening"], quiet["closing"]) == (0, 0) and len(taken) == 2  # rien de dû

    skipped = await scheduled.odds_snapshots(sessions, FREE, now=at)
    assert skipped["status"] == "skipped" and len(taken) == 2
    assert (await _last_run(engine, "odds_snapshots")).status == "skipped"  # pas une panne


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


def test_recalculation_does_not_need_the_api_key() -> None:
    # explicite : les variables d'environnement du poste comptent aussi pour Settings
    assert not tasks.has_api_key(_settings(api_sports_key=None))
    assert not tasks.has_api_key(_settings(api_sports_key="  "))
    assert tasks.has_api_key(_settings(api_sports_key="cle-de-test"))
