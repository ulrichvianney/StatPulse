"""Logos des équipes : choix des équipes, enregistrement, erreurs jamais gardées, arrêt propre.
Fournisseur simulé, images synthétiques seulement (règle 11)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from statpulse_core.models import (
    Competition,
    FeatureFlag,
    Fixture,
    Season,
    Team,
    TeamAlias,
    TeamLogo,
)
from statpulse_core.testing import synthetic_png
from statpulse_ingest import cli, logos
from statpulse_providers import ProviderError, RateLimited, check_png

NOW = datetime(2026, 12, 27, 3, tzinfo=UTC)
runner = CliRunner()


class FakeProvider:
    """Rend un PNG par identifiant ; une exception prévue pour certains."""

    def __init__(self, errors: dict[int, Exception] | None = None) -> None:
        self.errors = errors or {}
        self.calls: list[int] = []

    async def team_logo(self, external_id: int) -> Any:
        self.calls.append(external_id)
        if external_id in self.errors:
            raise self.errors[external_id]
        return check_png(synthetic_png(4, 4, (external_id % 256, 0, 0)))


async def _world(engine: AsyncEngine) -> dict[str, int]:
    """Alpha et Beta jouent dans 2 jours, Gamma et Delta dans 20 ; Epsilon n'a pas
    d'identifiant numérique, Zeta pas d'alias API-Sports."""
    async with AsyncSession(engine) as session, session.begin():
        comp = Competition(api_sports_id=39, name="Premier League", kind="league")
        session.add(comp)
        await session.flush()
        season = Season(competition_id=comp.id, year=2026)
        names = ("Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta")
        teams = {n: Team(internal_key=f"TST:{n}", name=n) for n in names}
        session.add_all([season, *teams.values()])
        await session.flush()
        for name, external in (("Alpha", "40"), ("Beta", "41"), ("Gamma", "42"), ("Delta", "43")):
            session.add(
                TeamAlias(team_id=teams[name].id, provider="api_sports", external_id=external)
            )
        session.add(TeamAlias(team_id=teams["Alpha"].id, provider="api_sports", external_id="900"))
        session.add(
            TeamAlias(team_id=teams["Epsilon"].id, provider="api_sports", external_id="x12")
        )
        session.add(TeamAlias(team_id=teams["Zeta"].id, provider="football_data", external_id="7"))

        def match(api_id: int, home: str, away: str, kickoff: datetime) -> Fixture:
            return Fixture(
                api_sports_id=api_id,
                competition_id=comp.id,
                season_id=season.id,
                kickoff_at=kickoff,
                status="NS",
                home_team_id=teams[home].id,
                away_team_id=teams[away].id,
                is_neutral=False,
            )

        session.add_all(
            [
                match(1, "Beta", "Alpha", NOW + timedelta(days=2)),
                match(2, "Gamma", "Delta", NOW + timedelta(days=20)),
                match(3, "Epsilon", "Zeta", NOW + timedelta(days=1)),
            ]
        )
        await session.flush()
        return {n: t.id for n, t in teams.items()}


async def test_teams_of_the_coming_week_first_then_all(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    ids = await _world(engine)
    async with AsyncSession(engine) as session:
        week = await logos.teams_needing_logos(session, now=NOW, days=7)
        everyone = await logos.teams_needing_logos(session, now=NOW, all_teams=True)
        limited = await logos.teams_needing_logos(session, now=NOW, all_teams=True, limit=2)
    # identifiant numérique le plus petit (40, pas 900) ; Epsilon et Zeta jamais demandés
    assert week == [(ids["Alpha"], 40), (ids["Beta"], 41)]
    assert everyone == [(ids[n], 40 + i) for i, n in enumerate(("Alpha", "Beta", "Gamma", "Delta"))]
    assert limited == everyone[:2]


async def test_logos_are_stored_and_errors_never_kept(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    ids = await _world(engine)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    pauses: list[float] = []

    async def sleep(seconds: float) -> None:
        pauses.append(seconds)

    provider: Any = FakeProvider({41: ProviderError("HTTP 404"), 43: RateLimited("HTTP 429")})
    run = await logos.sync_team_logos(
        sessions,
        provider,
        now=NOW,
        all_teams=True,
        sleep=sleep,
    )
    assert provider.calls == [40, 41, 42, 43]
    assert run.stored == 2 and run.missing == [ids["Beta"]] and run.stopped == "rate_limited"
    assert pauses == [logos.LOGO_PAUSE] * 3
    async with AsyncSession(engine) as session:
        stored = {row.team_id: row for row in (await session.execute(select(TeamLogo))).scalars()}
        data = await session.scalar(select(TeamLogo.data).where(TeamLogo.team_id == ids["Alpha"]))
    assert set(stored) == {ids["Alpha"], ids["Gamma"]}
    alpha = stored[ids["Alpha"]]
    assert alpha.external_id == "40" and alpha.content_type == "image/png"
    assert data == synthetic_png(4, 4, (40, 0, 0)) and len(alpha.sha256) == 64

    # passe suivante : seulement les équipes encore sans logo
    again: Any = FakeProvider()
    second = await logos.sync_team_logos(
        sessions,
        again,
        now=NOW,
        all_teams=True,
        pause=0,
    )
    assert again.calls == [41, 43] and second.stored == 2 and second.stopped is None

    # --refresh : tout est relu et remplacé (nouvelle empreinte si l'image change)
    changed: Any = FakeProvider()
    changed.team_logo = _changed_logo
    third = await logos.sync_team_logos(
        sessions,
        changed,
        now=NOW,
        all_teams=True,
        refresh=True,
        pause=0,
    )
    assert third.stored == 4
    async with AsyncSession(engine) as session:
        sha = await session.scalar(select(TeamLogo.sha256).where(TeamLogo.team_id == ids["Alpha"]))
    assert sha != alpha.sha256


async def _changed_logo(external_id: int) -> Any:
    return check_png(synthetic_png(6, 6, (0, external_id % 256, 0)))


async def test_flag_and_status(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    ids = await _world(engine)
    async with AsyncSession(engine) as session, session.begin():
        assert await logos.logos_enabled(session) is False  # migration : désactivé
        assert await logos.logo_status(session) == {
            "enabled": False,
            "stored": 0,
            "without_logo": 4,
        }
        media = check_png(synthetic_png())
        await logos.store_logo(session, ids["Alpha"], 40, media)
        session.add(
            FeatureFlag(key=logos.TEAM_LOGOS_FLAG, country="SN", platform="*", enabled=True)
        )
    async with AsyncSession(engine) as session:
        assert await logos.logos_enabled(session) is True  # activé dans un pays au moins
        assert await logos.logo_status(session) == {
            "enabled": True,
            "stored": 1,
            "without_logo": 3,
        }
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(update(FeatureFlag).values(enabled=False))
        assert await logos.logos_enabled(session) is False


# --------------------------------------------------------------------------- CLI


def _fake_run(value: Any) -> Any:
    def run(job: Any, *args: Any, **kwargs: Any) -> Any:
        return value

    return run


def test_cli_fetch_reports_what_happened(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_run", _fake_run(logos.LogoRun(stored=3, missing=[7])))
    result = runner.invoke(cli.app, ["logos", "fetch", "--all"])
    assert result.exit_code == 0, result.output
    assert "Logos enregistrés : 3." in result.output
    assert "1 équipe(s)" in result.output

    monkeypatch.setattr(cli, "_run", _fake_run(logos.LogoRun(stored=1, stopped="rate_limited")))
    result = runner.invoke(cli.app, ["logos", "fetch"])
    assert result.exit_code == 1
    assert "limite par minute du fournisseur" in result.output


def test_cli_status(monkeypatch: pytest.MonkeyPatch) -> None:
    status = {"enabled": False, "stored": 12, "without_logo": 3}
    monkeypatch.setattr(cli, "_run", _fake_run(status))
    result = runner.invoke(cli.app, ["logos", "status"])
    assert result.exit_code == 0, result.output
    assert "désactivé" in result.output and "12" in result.output and "3" in result.output
