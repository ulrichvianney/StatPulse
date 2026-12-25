"""Initialise le référentiel d'équipes et les alias openfootball (idempotent)."""

from typing import Any, cast

from sqlalchemy import CursorResult, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core.models import Team, TeamAlias
from statpulse_ingest.reference_data import COUNTRY_NAMES, TEAM_SEED

OPENFOOTBALL = "openfootball"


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
