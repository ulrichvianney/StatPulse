"""Cache brut des réponses fournisseur (table `raw_payloads`).

Règle 5 : une réponse en erreur n'est jamais mise en cache. Le cache est lu avant tout
appel ; une entrée plus ancienne que `max_age` est remplacée (supprimée puis réinsérée :
la table refuse tout UPDATE).
"""

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core import clock
from statpulse_core.models import RawPayload


def normalize_params(params: Mapping[str, Any] | None) -> dict[str, str]:
    """Paramètres sans valeur nulle, valeurs en texte, triés : base stable du hash."""
    return {str(k): str(v) for k, v in sorted((params or {}).items()) if v is not None}


def params_hash(provider: str, endpoint: str, params: Mapping[str, str]) -> str:
    raw = json.dumps([provider, endpoint, sorted(params.items())], separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def has_errors(body: object) -> bool:
    """Vrai si le champ `errors` (objet ou liste) n'est pas vide : erreur métier en HTTP 200."""
    if not isinstance(body, dict):
        return False
    return bool(body.get("errors"))


class RawPayloadStore:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get(
        self,
        provider: str,
        endpoint: str,
        params: Mapping[str, str],
        *,
        max_age: timedelta | None = None,
    ) -> dict[str, Any] | None:
        digest = params_hash(provider, endpoint, params)
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(RawPayload.body, RawPayload.fetched_at).where(
                        RawPayload.params_hash == digest
                    )
                )
            ).first()
        if row is None:
            return None
        body, fetched_at = row
        if max_age is not None and clock.real_now() - fetched_at > max_age:
            return None
        return body if isinstance(body, dict) else None

    async def fetched_at(
        self, provider: str, endpoint: str, params: Mapping[str, str]
    ) -> datetime | None:
        """Heure (réelle, UTC) de la réponse en cache pour cette requête, None s'il n'y en a pas."""
        digest = params_hash(provider, endpoint, params)
        async with self._sessions() as session:
            return await session.scalar(
                select(RawPayload.fetched_at).where(RawPayload.params_hash == digest)
            )

    async def put(
        self,
        provider: str,
        endpoint: str,
        params: Mapping[str, str],
        body: dict[str, Any],
        status: int,
    ) -> None:
        """Enregistre une réponse réussie. Refuse toute réponse portant des `errors`."""
        if has_errors(body):
            raise ValueError("une réponse en erreur ne se met jamais en cache")
        digest = params_hash(provider, endpoint, params)
        async with self._sessions() as session, session.begin():
            await session.execute(delete(RawPayload).where(RawPayload.params_hash == digest))
            session.add(
                RawPayload(
                    provider=provider,
                    endpoint=endpoint,
                    params=dict(params),
                    params_hash=digest,
                    body=body,
                    status=status,
                )
            )
