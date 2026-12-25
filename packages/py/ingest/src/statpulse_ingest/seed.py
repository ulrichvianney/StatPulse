"""Initialise le référentiel d'équipes et les alias openfootball (idempotent)."""

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core.models import Team, TeamAlias, UnmatchedEntity
from statpulse_ingest.reference_data import ALL_COUNTRY_NAMES, COUNTRY_NAMES, TEAM_SEED

OPENFOOTBALL = "openfootball"
API_SPORTS = "api_sports"
DEFAULT_ALIASES_CSV = Path("data/seeds/team_aliases_api_sports.csv")


async def seed_teams(session: AsyncSession) -> tuple[int, int]:
    """Crée les clubs du référentiel et leurs alias. Retourne (clubs créés, alias créés)."""
    existing = set((await session.execute(select(Team.internal_key))).scalars())
    created_teams = 0
    for key, (name, country_code, _aliases) in TEAM_SEED.items():
        if key not in existing:
            created_teams += 1
        await session.execute(
            insert(Team)
            .values(internal_key=key, name=name, country=COUNTRY_NAMES[country_code])
            .on_conflict_do_nothing(index_elements=["internal_key"])
        )
    ids = dict((await session.execute(select(Team.internal_key, Team.id))).all())
    created_aliases = 0
    for key, (_name, _country, aliases) in TEAM_SEED.items():
        for alias in aliases:
            result = await session.execute(
                insert(TeamAlias)
                .values(team_id=ids[key], provider=OPENFOOTBALL, name=alias)
                .on_conflict_do_nothing()
            )
            created_aliases += cast("CursorResult[Any]", result).rowcount or 0
    return created_teams, created_aliases


@dataclass
class AliasSeedResult:
    teams_created: int = 0
    aliases_created: int = 0
    unmatched_resolved: int = 0
    unmatched_remaining: int = 0
    conflicts: list[str] = field(default_factory=list)


def read_aliases_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


async def seed_team_aliases(
    session: AsyncSession, path: Path = DEFAULT_ALIASES_CSV
) -> AliasSeedResult:
    """Relie les ids API-Sports au référentiel (idempotent).

    Crée les équipes manquantes (clé interne `PAYS:Nom`) et leurs alias API-Sports. Un id déjà
    rattaché à une AUTRE équipe n'est jamais écrasé : il est signalé dans `conflicts`.
    Résout ensuite les entrées de `unmatched_entities` dont l'id est maintenant connu.
    """
    result = AliasSeedResult()
    rows = read_aliases_csv(path)
    known = set((await session.execute(select(Team.internal_key))).scalars())
    for row in rows:
        key, code = row["internal_key"], row["country_code"]
        if key not in known:
            result.teams_created += 1
            known.add(key)
        await session.execute(
            insert(Team)
            .values(
                internal_key=key,
                name=row["internal_name"],
                country=ALL_COUNTRY_NAMES.get(code, code),
            )
            .on_conflict_do_nothing(index_elements=["internal_key"])
        )
    team_ids = dict((await session.execute(select(Team.internal_key, Team.id))).all())
    attached = {
        ext: team_id
        for ext, team_id in (
            await session.execute(
                select(TeamAlias.external_id, TeamAlias.team_id).where(
                    TeamAlias.provider == API_SPORTS, TeamAlias.external_id.is_not(None)
                )
            )
        ).all()
        if ext is not None
    }
    for row in rows:
        ext, team_id = row["api_sports_team_id"], team_ids[row["internal_key"]]
        if ext in attached:
            if attached[ext] != team_id:
                result.conflicts.append(
                    f"id {ext} ({row['api_sports_name']}) déjà rattaché à une autre équipe que "
                    f"{row['internal_key']}"
                )
            continue
        await session.execute(
            insert(TeamAlias).values(team_id=team_id, provider=API_SPORTS, external_id=ext)
        )
        attached[ext] = team_id
        result.aliases_created += 1

    resolved = await session.execute(
        update(UnmatchedEntity)
        .where(
            UnmatchedEntity.provider == API_SPORTS,
            UnmatchedEntity.entity_type == "team",
            UnmatchedEntity.resolved.is_(False),
            UnmatchedEntity.external_id.in_(list(attached)),
        )
        .values(resolved=True)
    )
    result.unmatched_resolved = cast("CursorResult[Any]", resolved).rowcount or 0
    result.unmatched_remaining = len(
        (
            await session.execute(
                select(UnmatchedEntity.id).where(UnmatchedEntity.resolved.is_(False))
            )
        ).all()
    )
    return result
