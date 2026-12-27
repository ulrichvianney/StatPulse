"""Rapport de qualité, adoption explicite des équipes, CLI."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from typer.testing import CliRunner

from statpulse_core.models import Team, TeamAlias, UnmatchedEntity
from statpulse_core.settings import Settings
from statpulse_ingest import cli
from statpulse_ingest import sync as ingest_sync
from statpulse_ingest.normalize import ingest_fixtures, upsert_competition
from statpulse_ingest.report import ReportRow, build_report, format_report
from statpulse_ingest.resolver import TeamResolver
from statpulse_ingest.unmatched import UnmatchedError, adopt_team, list_unmatched, map_team
from statpulse_providers import Plan, QuotaExceeded
from statpulse_providers.config import API_SPORTS_COMPETITIONS

FIXTURES = Path(__file__).parent / "fixtures"


async def load_fixtures(engine: AsyncEngine) -> dict[str, int]:
    body: dict[str, Any] = json.loads((FIXTURES / "fixtures_39_2024.json").read_text("utf-8"))
    async with async_sessionmaker(engine)() as s, s.begin():
        await upsert_competition(s, API_SPORTS_COMPETITIONS[0])
        resolver = await TeamResolver.load(s, "api_sports")
        return dict(await ingest_fixtures(s, body, resolver))


def row(**overrides: int) -> ReportRow:
    base = {"competition": 39, "name": "Premier League", "season": 2024, "fixtures": 380,
            "with_result": 380, "with_absences": 380, "with_player_stats": 380,
            "duplicates": 0, "unmatched": 0}  # fmt: skip
    return ReportRow(**{**base, **overrides})  # type: ignore[arg-type]


# --- rapport --------------------------------------------------------------------------


def test_gate_requires_coverage_no_duplicate_and_nothing_unmatched() -> None:
    assert row().ok
    assert not row(with_result=360).ok  # 94,7 % : sous la cible
    assert row(with_result=362).ok  # 95,3 %
    assert not row(with_player_stats=100).ok
    assert not row(duplicates=1).ok
    assert not row(unmatched=1).ok
    assert row(fixtures=0, with_result=0).pct(0) == 0.0


def test_results_are_measured_on_matches_already_due() -> None:
    # saison en cours : 190 matchs joués sur 380, tous avec leur résultat
    assert row(due=190, with_result=190).ok
    assert not row(due=190, with_result=170).ok  # 89,5 % des matchs joués
    assert row(due=0, with_result=0, with_player_stats=380).ok  # saison pas commencée
    assert ReportRow(**{**row().__dict__, "due": 0, "finished": 0}).details_ok


def test_gate_ignores_player_stats_the_provider_does_not_cover() -> None:
    old = ReportRow(**{**row().__dict__, "with_player_stats": 0, "with_absences": 0,
                       "coverage": {"players": False, "injuries": False}})  # fmt: skip
    assert old.ok and not old.players_covered  # saison ancienne : jugée sur les résultats
    assert not ReportRow(**{**old.__dict__, "with_result": 300}).ok
    assert format_report([old]).split("\n")[2].count("n.c.") == 2  # absences et stats joueurs
    assert not row(with_player_stats=0).ok  # couverture inconnue : la porte s'applique


async def test_report_counts_results_and_unmatched(teams: AsyncEngine) -> None:
    await load_fixtures(teams)
    async with async_sessionmaker(teams)() as s:
        (r,) = await build_report(s)
        assert await build_report(s, competition=140) == []
        assert len(await build_report(s, competition=39, season=2024)) == 1
    assert (r.fixtures, r.with_result, r.duplicates, r.unmatched) == (4, 3, 0, 1)
    assert (r.with_absences, r.with_player_stats) == (0, 0)
    text = format_report([r])
    assert "Premier League" in text
    assert "75.0%" in text
    assert "à revoir" in text


def test_empty_report_tells_what_to_do() -> None:
    assert "statpulse ingest backfill" in format_report([])


# --- adoption explicite ---------------------------------------------------------------


async def test_adopt_creates_team_explicitly_then_fixture_is_ingested(teams: AsyncEngine) -> None:
    await load_fixtures(teams)
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    async with sessions() as s:
        (entity,) = await list_unmatched(s)
    assert entity.name == "Delta City"

    async with sessions() as s, s.begin():
        team = await adopt_team(s, entity.id)  # pays déduit : compétition 39 -> England
    assert team.internal_key == "ENG:Delta City"
    assert team.country == "England"
    async with sessions() as s:
        assert await list_unmatched(s) == []
        ids = set((await s.execute(select(TeamAlias.external_id))).scalars())
    assert "9004" in ids

    stats = await load_fixtures(teams)  # réponse déjà en cache en vrai : aucune requête
    assert stats["fixtures"] == 5
    assert "skipped_unmatched_team" not in stats

    async with sessions() as s, s.begin():
        with pytest.raises(UnmatchedError, match="déjà traitée"):
            await adopt_team(s, entity.id)


async def test_map_links_to_existing_team_and_unknown_key_fails(teams: AsyncEngine) -> None:
    await load_fixtures(teams)
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    async with sessions() as s:
        (entity,) = await list_unmatched(s)
    async with sessions() as s, s.begin():
        with pytest.raises(UnmatchedError, match="introuvable"):
            await map_team(s, entity.id, "TST:Nulle Part")
    async with sessions() as s, s.begin():
        team = await map_team(s, entity.id, "TST:Gamma Town")
    async with sessions() as s:
        alias = (
            await s.execute(select(TeamAlias).where(TeamAlias.external_id == "9004"))
        ).scalar_one()
        assert alias.team_id == team.id
        assert (await s.get(UnmatchedEntity, entity.id)).resolved  # type: ignore[union-attr]


async def test_adopt_in_a_cup_requires_an_explicit_key(teams: AsyncEngine) -> None:
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    async with sessions() as s, s.begin():
        s.add(
            UnmatchedEntity(
                provider="api_sports",
                entity_type="team",
                key="1",
                external_id="1",
                name="Club Européen",
                context={"competition": 2},
            )  # fmt: skip
        )
    async with sessions() as s:
        (entity,) = await list_unmatched(s)
    async with sessions() as s, s.begin():
        with pytest.raises(UnmatchedError, match="--key"):
            await adopt_team(s, entity.id)
    async with sessions() as s, s.begin():
        team = await adopt_team(s, entity.id, key="POR:Club Européen")
    assert team.internal_key == "POR:Club Européen"
    async with sessions() as s:
        assert await s.scalar(select(Team.id).where(Team.internal_key == "POR:Club Européen"))


# --- CLI ------------------------------------------------------------------------------


def test_cli_help_lists_commands() -> None:
    result = CliRunner().invoke(cli.app, ["--help"])
    assert result.exit_code == 0
    for word in ("data-report", "provider", "ingest", "unmatched", "seed"):
        assert word in result.output


def test_cli_data_report_without_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(_env_file=None))  # type: ignore[call-arg]
    result = CliRunner().invoke(cli.app, ["data-report"])
    assert result.exit_code == 2
    assert "DATABASE_URL" in result.output


def test_cli_backfill_without_key_never_prints_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("API_SPORTS_KEY", raising=False)  # une clé peut exister dans le shell
    settings = Settings(_env_file=None, database_url="postgresql://u:p@localhost/x")  # type: ignore[call-arg]
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(
        cli,
        "create_engine",
        lambda **_: create_async_engine("postgresql+asyncpg://u:p@localhost/x"),
    )
    result = CliRunner().invoke(cli.app, ["ingest", "backfill", "-c", "39", "-s", "2024"])
    assert result.exit_code == 2
    assert "API_SPORTS_KEY" in result.output


def test_cli_turns_quota_errors_into_a_readable_message(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeProvider:
        plan = Plan.FREE

        async def refresh_status(self) -> None:  # /status : jamais bloqué par le quota
            return None

        async def aclose(self) -> None:
            return None

    settings = Settings(_env_file=None, database_url="postgresql://u:p@localhost/x")  # type: ignore[call-arg]
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "build_api_sports", lambda *_: FakeProvider())
    monkeypatch.setattr(
        cli,
        "create_engine",
        lambda **_: create_async_engine("postgresql+asyncpg://u:p@localhost/x"),
    )

    async def quota_job(*_: Any) -> None:
        raise QuotaExceeded("api_sports : 3 requête(s) restante(s) sur 100")

    monkeypatch.setattr(ingest_sync, "backfill_plan", quota_job)
    result = CliRunner().invoke(cli.app, ["ingest", "backfill", "-c", "39", "-s", "2024"])
    assert result.exit_code == 1
    assert "Quota atteint" in result.output
    assert "minuit UTC" in result.output
    assert "Traceback" not in result.output
