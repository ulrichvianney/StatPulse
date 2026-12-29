"""Garde-fou de quota (règle 5) : refuse d'appeler sous la réserve.

L'en-tête `x-ratelimit-requests-remaining` peut être en retard : on compte aussi
nous-mêmes les appels (table `provider_quota`, jour UTC) et on s'arrête au plus bas
des deux restes.
"""

import math
from collections.abc import Callable
from datetime import UTC, date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core import clock
from statpulse_core.models import ProviderQuota
from statpulse_providers.errors import QuotaExceeded


def utc_today() -> date:
    return clock.real_now().astimezone(UTC).date()


class QuotaGuard:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        provider: str,
        *,
        default_limit: int,
        reserve_fraction: float = 0.05,
        today: Callable[[], date] = utc_today,
    ) -> None:
        self._sessions = sessions
        self._provider = provider
        self._default_limit = default_limit
        self._reserve_fraction = reserve_fraction
        self._today = today

    async def remaining(self) -> tuple[int, int]:
        """(requêtes restantes aujourd'hui, limite du jour), au plus bas des deux sources."""
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(
                        ProviderQuota.calls_counted,
                        ProviderQuota.daily_limit,
                        ProviderQuota.last_remaining,
                    ).where(
                        ProviderQuota.provider == self._provider, ProviderQuota.day == self._today()
                    )
                )
            ).first()
        counted, limit, last_remaining = row if row else (0, None, None)
        limit = limit or self._default_limit
        remaining = limit - counted
        if last_remaining is not None:
            remaining = min(remaining, last_remaining)
        return max(remaining, 0), limit

    async def ensure_available(self) -> None:
        remaining, limit = await self.remaining()
        reserve = math.ceil(limit * self._reserve_fraction)
        if remaining <= reserve:
            raise QuotaExceeded(
                f"{self._provider} : {remaining} requête(s) restante(s) sur {limit} aujourd'hui,"
                f" réserve de {reserve} : appel refusé"
            )

    async def record_call(
        self, *, remaining: int | None, limit: int | None = None, counted: bool = True
    ) -> None:
        """Compte l'appel (sauf `counted=False`) et mémorise le reste lu dans l'en-tête."""
        values = {
            "provider": self._provider,
            "day": self._today(),
            "calls_counted": 1 if counted else 0,
            "daily_limit": limit,
            "last_remaining": remaining,
        }
        stmt = insert(ProviderQuota).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[ProviderQuota.provider, ProviderQuota.day],
            set_={
                "calls_counted": ProviderQuota.calls_counted + values["calls_counted"],
                "daily_limit": stmt.excluded.daily_limit
                if limit is not None
                else ProviderQuota.daily_limit,
                "last_remaining": stmt.excluded.last_remaining
                if remaining is not None
                else ProviderQuota.last_remaining,
                "updated_at": clock.real_now(),
            },
        )
        async with self._sessions() as session, session.begin():
            await session.execute(stmt)

    async def mark_exhausted(self) -> None:
        """Le fournisseur dit que le quota est épuisé (HTTP 429 ou message) : reste à zéro."""
        await self.record_call(remaining=0, counted=False)

    async def record_status(self, *, limit: int, used: int | None) -> None:
        """Quota lu dans /status : limite du jour et requêtes déjà consommées chez le fournisseur.

        N'ajoute aucun appel à notre compteur ; la limite lue remplace la valeur par défaut.
        """
        remaining = None if used is None else max(limit - used, 0)
        await self.record_call(remaining=remaining, limit=limit, counted=False)
