"""Logos des équipes : téléchargés une fois chez le fournisseur, gardés en base, servis par l'API.

L'app n'appelle jamais le fournisseur ; elle lit `/v1/teams/{id}/logo`. Le drapeau
`team_logos_enabled` (désactivé par défaut) commande la passe de nuit et l'affichage dans l'app.
Chaque logo est un PNG contrôlé (`check_png`) ; une erreur n'est jamais stockée, l'équipe est
simplement reprise à la passe suivante. Heure réelle (ingestion).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import Integer, cast, exists, func, select, union_all
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core import clock
from statpulse_core.models import FeatureFlag, Fixture, TeamAlias, TeamLogo
from statpulse_ingest.normalize import PROVIDER
from statpulse_providers import (
    ApiSportsProvider,
    MediaFile,
    NetworkFailure,
    ProviderError,
    QuotaExceeded,
    RateLimited,
)

log = logging.getLogger("statpulse.ingest.logos")

TEAM_LOGOS_FLAG = "team_logos_enabled"
# Pause entre deux images : le fournisseur limite aussi les appels à son hôte d'images.
LOGO_PAUSE = 1.0

Sessions = async_sessionmaker[AsyncSession]


async def logos_enabled(session: AsyncSession) -> bool:
    """Vrai si le drapeau est activé pour au moins un pays ou une plateforme."""
    return bool(
        await session.scalar(
            select(
                exists().where(FeatureFlag.key == TEAM_LOGOS_FLAG, FeatureFlag.enabled.is_(True))
            )
        )
    )


async def teams_needing_logos(
    session: AsyncSession,
    *,
    now: datetime,
    days: int = 7,
    all_teams: bool = False,
    refresh: bool = False,
    limit: int | None = None,
) -> list[tuple[int, int]]:
    """(équipe, identifiant API-Sports) à télécharger, le prochain match d'abord.

    Équipes qui jouent entre la veille et `days` jours (ou toutes avec `all_teams`), qui ont un
    identifiant API-Sports numérique (le plus petit s'il y en a plusieurs) et pas encore de
    logo (ou toutes avec `refresh`).
    """
    alias = (
        select(
            TeamAlias.team_id.label("team_id"),
            func.min(cast(TeamAlias.external_id, Integer)).label("external_id"),
        )
        .where(TeamAlias.provider == PROVIDER, TeamAlias.external_id.regexp_match("^[0-9]{1,9}$"))
        .group_by(TeamAlias.team_id)
        .subquery()
    )
    query = select(alias.c.team_id, alias.c.external_id)
    if not all_teams:
        window = (Fixture.kickoff_at >= now - timedelta(days=1)) & (
            Fixture.kickoff_at <= now + timedelta(days=days)
        )
        sides = union_all(
            select(Fixture.home_team_id.label("team_id"), Fixture.kickoff_at).where(window),
            select(Fixture.away_team_id.label("team_id"), Fixture.kickoff_at).where(window),
        ).subquery()
        upcoming = (
            select(sides.c.team_id, func.min(sides.c.kickoff_at).label("next_kickoff"))
            .group_by(sides.c.team_id)
            .subquery()
        )
        query = query.join(upcoming, upcoming.c.team_id == alias.c.team_id).order_by(
            upcoming.c.next_kickoff, alias.c.team_id
        )
    else:
        query = query.order_by(alias.c.team_id)
    if not refresh:
        query = query.where(~exists().where(TeamLogo.team_id == alias.c.team_id))
    if limit is not None:
        query = query.limit(limit)
    return [(int(team), int(external)) for team, external in (await session.execute(query)).all()]


@dataclass
class LogoRun:
    """Bilan d'une passe : logos enregistrés, équipes sans logo valable, arrêt éventuel."""

    stored: int = 0
    missing: list[int] = field(default_factory=list)
    stopped: str | None = None  # quota | rate_limited | network

    def summary(self) -> dict[str, object]:
        out: dict[str, object] = {"stored": self.stored, "missing": len(self.missing)}
        if self.stopped:
            out["stopped"] = self.stopped
        return out


async def store_logo(
    session: AsyncSession, team_id: int, external_id: int, media: MediaFile
) -> None:
    """Ajoute ou remplace le logo d'une équipe (heure réelle de réception)."""
    values = {
        "team_id": team_id,
        "provider": PROVIDER,
        "external_id": str(external_id),
        "content_type": media.content_type,
        "data": media.data,
        "sha256": media.sha256,
        "fetched_at": clock.real_now(),
    }
    statement = insert(TeamLogo).values(**values)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[TeamLogo.team_id],
            set_={k: statement.excluded[k] for k in values if k != "team_id"},
        )
    )


async def sync_team_logos(
    sessions: Sessions,
    provider: ApiSportsProvider,
    *,
    now: datetime,
    days: int = 7,
    all_teams: bool = False,
    refresh: bool = False,
    limit: int | None = None,
    pause: float = LOGO_PAUSE,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> LogoRun:
    """Télécharge les logos manquants (voir `teams_needing_logos`), un par un.

    Un logo absent ou invalide (404, image refusée) est noté et la passe continue ; quota,
    limite par minute ou réseau coupé l'arrêtent (motif dans `stopped`), ce qui est déjà
    enregistré reste. Chaque logo est enregistré dès qu'il est reçu.
    """
    async with sessions() as session:
        targets = await teams_needing_logos(
            session, now=now, days=days, all_teams=all_teams, refresh=refresh, limit=limit
        )
    run = LogoRun()
    for index, (team_id, external_id) in enumerate(targets):
        if index and pause:
            await sleep(pause)
        try:
            media = await provider.team_logo(external_id)
        except QuotaExceeded:
            run.stopped = "quota"
            break
        except RateLimited:
            run.stopped = "rate_limited"
            break
        except NetworkFailure:
            run.stopped = "network"
            break
        except ProviderError as exc:
            log.info("logo de l'équipe %s indisponible : %s", team_id, exc)
            run.missing.append(team_id)
            continue
        async with sessions() as session, session.begin():
            await store_logo(session, team_id, external_id, media)
        run.stored += 1
    return run


async def logo_status(session: AsyncSession) -> dict[str, int | bool]:
    """Drapeau, logos enregistrés et équipes (avec identifiant API-Sports) encore sans logo."""
    with_alias = (
        select(TeamAlias.team_id)
        .where(TeamAlias.provider == PROVIDER, TeamAlias.external_id.regexp_match("^[0-9]{1,9}$"))
        .distinct()
        .subquery()
    )
    stored = int(await session.scalar(select(func.count()).select_from(TeamLogo)) or 0)
    without = int(
        await session.scalar(
            select(func.count())
            .select_from(with_alias)
            .where(~exists().where(TeamLogo.team_id == with_alias.c.team_id))
        )
        or 0
    )
    return {"enabled": await logos_enabled(session), "stored": stored, "without_logo": without}
