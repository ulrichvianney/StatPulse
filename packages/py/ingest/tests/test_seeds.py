"""Alias d'équipes API-Sports (data/seeds) et terrain neutre des finales."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from statpulse_core.models import Fixture, Team, TeamAlias, UnmatchedEntity
from statpulse_ingest.normalize import ingest_fixtures, is_neutral_venue, upsert_competition
from statpulse_ingest.reference_data import ALL_COUNTRY_NAMES, TEAM_SEED
from statpulse_ingest.resolver import TeamResolver
from statpulse_ingest.seed import (
    DEFAULT_ALIASES_CSV,
    read_aliases_csv,
    seed_team_aliases,
    seed_teams,
)
from statpulse_providers.config import API_SPORTS_COMPETITIONS

ROOT = Path(__file__).resolve().parents[4]
CSV = ROOT / DEFAULT_ALIASES_CSV
FIXTURES = Path(__file__).parent / "fixtures"


async def n(engine: AsyncEngine, model: type) -> int:
    async with async_sessionmaker(engine)() as s:
        return int(await s.scalar(select(func.count()).select_from(model)) or 0)


# --- le fichier lui-même ----------------------------------------------------------------


def test_csv_is_consistent_with_the_reference() -> None:
    rows = read_aliases_csv(CSV)
    assert len(rows) == 165
    assert len({r["api_sports_team_id"] for r in rows}) == 165
    assert len({r["internal_key"] for r in rows}) == 165
    assert all(r["internal_key"].startswith(r["country_code"] + ":") for r in rows)
    assert {r["country_code"] for r in rows} <= set(ALL_COUNTRY_NAMES)
    # Les 52 clubs du référentiel initial gardent la même clé interne : aucun doublon créé.
    assert set(TEAM_SEED) <= {r["internal_key"] for r in rows}


# --- import -----------------------------------------------------------------------------


async def test_seed_team_aliases_is_idempotent(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine)
    async with sessions() as s, s.begin():
        await seed_teams(s)
    async with sessions() as s, s.begin():
        first = await seed_team_aliases(s, CSV)
    async with sessions() as s, s.begin():
        second = await seed_team_aliases(s, CSV)
    assert (first.teams_created, first.aliases_created) == (165 - 52, 165)
    assert first.conflicts == []
    assert (second.teams_created, second.aliases_created) == (0, 0)
    assert await n(engine, Team) == 165
    async with sessions() as s:
        by_key = {t.internal_key: t for t in (await s.execute(select(Team))).scalars()}
    assert by_key["POR:FC Porto"].country == "Portugal" if "POR:FC Porto" in by_key else True
    assert all(t.country for t in by_key.values())


async def test_existing_alias_on_another_team_is_reported_not_overwritten(
    migrated: tuple[AsyncEngine, str],
) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine)
    rows = read_aliases_csv(CSV)
    target = rows[0]
    async with sessions() as s, s.begin():
        other = Team(internal_key="TST:Autre", name="Autre", country="England")
        s.add(other)
        await s.flush()
        other_id = other.id
        s.add(
            TeamAlias(
                team_id=other_id, provider="api_sports", external_id=target["api_sports_team_id"]
            )
        )
    async with sessions() as s, s.begin():
        result = await seed_team_aliases(s, CSV)
    assert len(result.conflicts) == 1
    assert target["api_sports_team_id"] in result.conflicts[0]
    async with sessions() as s:
        alias = (
            await s.execute(
                select(TeamAlias).where(TeamAlias.external_id == target["api_sports_team_id"])
            )
        ).scalar_one()
        assert alias.team_id == other_id  # inchangé


async def test_pending_unmatched_entities_are_resolved(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine)
    known_id = read_aliases_csv(CSV)[0]["api_sports_team_id"]
    async with sessions() as s, s.begin():
        for ext, name in ((known_id, "Connu"), ("99999999", "Vraiment inconnu")):
            s.add(
                UnmatchedEntity(
                    provider="api_sports", entity_type="team", key=ext, external_id=ext, name=name
                )
            )
    async with sessions() as s, s.begin():
        result = await seed_team_aliases(s, CSV)
    assert (result.unmatched_resolved, result.unmatched_remaining) == (1, 1)


# --- terrain neutre ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("competition", "round_name", "expected"),
    [
        (2, "Final", True),
        (3, "Final", True),
        (2, "Semi-finals", False),
        (2, "Quarter-finals", False),
        (2, "League Stage - 8", False),
        (39, "Final", False),
        (2, None, False),
    ],
)
def test_only_european_finals_are_neutral(
    competition: int, round_name: str | None, expected: bool
) -> None:
    assert is_neutral_venue(competition, round_name) is expected


async def test_final_is_stored_as_neutral(teams: AsyncEngine) -> None:
    body: dict[str, Any] = json.loads((FIXTURES / "fixtures_39_2024.json").read_text("utf-8"))
    base = body["response"][0]
    items = []
    for fid, comp, rnd in ((1, 2, "Final"), (2, 2, "Semi-finals"), (3, 39, "Final")):
        item = copy.deepcopy(base)
        item["fixture"]["id"] = fid
        item["league"].update(id=comp, round=rnd)
        items.append(item)
    body["response"] = items
    async with async_sessionmaker(teams)() as s, s.begin():
        for config in API_SPORTS_COMPETITIONS:
            await upsert_competition(s, config)
        resolver = await TeamResolver.load(s, "api_sports")
        await ingest_fixtures(s, body, resolver)
    async with async_sessionmaker(teams)() as s:
        flags = dict((await s.execute(select(Fixture.api_sports_id, Fixture.is_neutral))).all())
    assert flags == {1: True, 2: False, 3: False}
