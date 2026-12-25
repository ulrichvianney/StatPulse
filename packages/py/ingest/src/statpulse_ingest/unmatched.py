"""Traitement explicite des entités non rapprochées (jamais automatique)."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core.models import Team, TeamAlias, UnmatchedEntity
from statpulse_providers.config import API_SPORTS_COMPETITIONS

COUNTRY_CODES = {
    "England": "ENG",
    "Spain": "ESP",
    "Italy": "ITA",
    "Germany": "GER",
    "France": "FRA",
}


class UnmatchedError(Exception):
    pass


async def list_unmatched(session: AsyncSession) -> list[UnmatchedEntity]:
    return list(
        (
            await session.execute(
                select(UnmatchedEntity)
                .where(UnmatchedEntity.resolved.is_(False))
                .order_by(UnmatchedEntity.id)
            )
        ).scalars()
    )


async def _get(session: AsyncSession, entity_id: int) -> UnmatchedEntity:
    entity = await session.get(UnmatchedEntity, entity_id)
    if entity is None or entity.resolved:
        raise UnmatchedError(f"entité {entity_id} introuvable ou déjà traitée")
    if entity.entity_type != "team" or entity.external_id is None:
        raise UnmatchedError("seules les équipes avec un identifiant fournisseur sont gérées")
    return entity


def _default_key(entity: UnmatchedEntity) -> str:
    """« PAYS:Nom » (convention du prototype), pays déduit de la compétition du contexte."""
    comp_id = (entity.context or {}).get("competition")
    country = next((c.country for c in API_SPORTS_COMPETITIONS if c.api_sports_id == comp_id), None)
    code = COUNTRY_CODES.get(country or "")
    if code is None or not entity.name:
        raise UnmatchedError(
            "pays introuvable (coupe d'Europe ?) : donner la clé interne avec --key PAYS:Nom"
        )
    return f"{code}:{entity.name}"


async def adopt_team(session: AsyncSession, entity_id: int, key: str | None = None) -> Team:
    """Crée explicitement une nouvelle équipe interne pour une entité non rapprochée."""
    entity = await _get(session, entity_id)
    internal_key = key or _default_key(entity)
    if await session.scalar(select(Team.id).where(Team.internal_key == internal_key)):
        raise UnmatchedError(f"la clé {internal_key} existe déjà : utiliser `map` pour la lier")
    country_code = internal_key.split(":", 1)[0]
    country = next((n for n, c in COUNTRY_CODES.items() if c == country_code), None)
    team = Team(internal_key=internal_key, name=entity.name or internal_key, country=country)
    session.add(team)
    await session.flush()
    await _link(session, entity, team.id)
    return team


async def map_team(session: AsyncSession, entity_id: int, team_key: str) -> Team:
    """Rattache l'entité à une équipe interne existante."""
    entity = await _get(session, entity_id)
    team = (
        await session.execute(select(Team).where(Team.internal_key == team_key))
    ).scalar_one_or_none()
    if team is None:
        raise UnmatchedError(f"équipe {team_key} introuvable")
    await _link(session, entity, team.id)
    return team


async def _link(session: AsyncSession, entity: UnmatchedEntity, team_id: int) -> None:
    await session.execute(
        insert(TeamAlias)
        .values(team_id=team_id, provider=entity.provider, external_id=entity.external_id)
        .on_conflict_do_nothing()
    )
    entity.resolved = True
