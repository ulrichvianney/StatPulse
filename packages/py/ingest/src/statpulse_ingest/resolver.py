"""Rapprochement des équipes fournisseur avec le référentiel interne.

Une équipe inconnue n'est JAMAIS créée en silence : elle part dans `unmatched_entities`
(visible dans les logs et par `statpulse unmatched list`). Seules des commandes explicites
créent une équipe : `statpulse unmatched adopt`, `unmatched adopt-all --yes` (après aperçu),
et `seed teams` ou `seed team-aliases` (référentiel versionné dans le repo).
"""

import logging
from collections import defaultdict
from typing import Any

from sqlalchemy import ColumnClause, func, literal_column, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core.models import Team, TeamAlias, UnmatchedEntity, utcnow
from statpulse_ingest.names import normalize_name
from statpulse_ingest.reference_data import LEAGUE_COUNTRY_CODES

log = logging.getLogger("statpulse.ingest")

_EMPTY_JSONB: ColumnClause[Any] = literal_column("'{}'::jsonb")


async def record_unmatched(
    session: AsyncSession,
    *,
    provider: str,
    entity_type: str,
    external_id: str | None,
    name: str | None,
    context: dict[str, Any] | None = None,
) -> None:
    """Ajoute (ou incrémente) une entité non rapprochée, et la signale dans les logs."""
    key = external_id or name or "?"
    stmt = insert(UnmatchedEntity).values(
        provider=provider,
        entity_type=entity_type,
        key=key,
        external_id=external_id,
        name=name,
        context=context,
    )
    stmt = stmt.on_conflict_do_update(
        constraint="uq_unmatched_entities_key",
        set_={
            "occurrences": UnmatchedEntity.occurrences + 1,
            "last_seen_at": utcnow(),
            "name": stmt.excluded.name,
            # le contexte s'enrichit : le pays lu dans /teams reste après la lecture des matchs
            "context": func.coalesce(UnmatchedEntity.context, _EMPTY_JSONB).op("||")(
                func.coalesce(stmt.excluded.context, _EMPTY_JSONB)
            ),
        },
    )
    await session.execute(stmt)
    log.warning("entité non rapprochée : %s %s %r (%s)", provider, entity_type, name, external_id)


class TeamResolver:
    """Charge les alias en mémoire (quelques centaines de lignes) puis résout sans requête.

    Un identifiant déjà en attente dans `unmatched_entities` n'est jamais rattaché ensuite par
    son nom : une équipe de même nom apparue entre-temps peut être un homonyme d'un autre pays.
    `unmatched map` ou `adopt` décide, avant que le moindre match soit écrit sous ce club.
    """

    def __init__(self, provider: str) -> None:
        self.provider = provider
        self._by_id: dict[str, int] = {}
        self._by_name: dict[str, set[int]] = defaultdict(set)
        self._queued: set[str] = set()  # identifiants en attente dans la file
        self.unmatched: set[str] = set()

    @classmethod
    async def load(cls, session: AsyncSession, provider: str) -> "TeamResolver":
        resolver = cls(provider)
        rows = (
            await session.execute(
                select(TeamAlias.team_id, TeamAlias.provider, TeamAlias.external_id, TeamAlias.name)
            )
        ).all()
        for team_id, alias_provider, external_id, name in rows:
            if external_id is not None and alias_provider == provider:
                resolver._by_id[external_id] = team_id
            resolver._index_name(name, team_id)
        for team_id, name in (await session.execute(select(Team.id, Team.name))).all():
            resolver._index_name(name, team_id)
        queued = await session.execute(
            select(UnmatchedEntity.external_id).where(
                UnmatchedEntity.provider == provider,
                UnmatchedEntity.entity_type == "team",
                UnmatchedEntity.resolved.is_(False),
                UnmatchedEntity.external_id.is_not(None),
            )
        )
        resolver._queued = {ext for ext in queued.scalars() if ext is not None}
        return resolver

    def _index_name(self, name: str | None, team_id: int) -> None:
        # un nom sans lettre latine ni chiffre se normalise en "" : il ne relierait que du vide
        if name and (normalized := normalize_name(name)):
            self._by_name[normalized].add(team_id)

    async def resolve(
        self,
        session: AsyncSession,
        external_id: int | str,
        name: str,
        *,
        context: dict[str, Any] | None = None,
    ) -> int | None:
        """Id de l'équipe interne, ou None (entité mise en file « non rapprochée »)."""
        ext = str(external_id)
        if ext in self._by_id:
            return self._by_id[ext]
        candidates = self._by_name.get(normalize_name(name), set())
        if len(candidates) == 1 and ext not in self._queued:
            (team_id,) = candidates
            # Le nom correspond à une seule équipe : on mémorise l'identifiant fournisseur.
            await session.execute(
                insert(TeamAlias)
                .values(team_id=team_id, provider=self.provider, external_id=ext)
                .on_conflict_do_nothing()
            )
            self._by_id[ext] = team_id
            return team_id
        if len(candidates) > 1:
            reason = "ambigu"
        elif candidates:
            reason = "à confirmer"  # en attente avant que ce nom soit connu : `map` décide
        else:
            reason = "inconnu"
        ctx = {**(context or {}), "reason": reason}
        if ctx.get("competition") in LEAGUE_COUNTRY_CODES:
            # gardé à part : une coupe d'Europe lue ensuite ne change pas le pays du club
            ctx["league"] = ctx["competition"]
        await record_unmatched(
            session,
            provider=self.provider,
            entity_type="team",
            external_id=ext,
            name=name,
            context=ctx,
        )
        self.unmatched.add(ext)
        return None
