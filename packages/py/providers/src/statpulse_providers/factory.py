"""Construction d'un fournisseur à partir de la configuration."""

import logging
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core.settings import Settings
from statpulse_providers.api_sports import RETRY_WAITS, ApiSportsProvider, Plan
from statpulse_providers.cache import RawPayloadStore
from statpulse_providers.config import (
    API_SPORTS_BASE_URL,
    API_SPORTS_DEFAULT_DAILY_LIMIT,
    API_SPORTS_MEDIA_URL,
)
from statpulse_providers.quota import QuotaGuard

log = logging.getLogger("statpulse.providers")


def build_api_sports(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    *,
    timeout: float = 30.0,
    retry_waits: Sequence[float] = RETRY_WAITS,
) -> ApiSportsProvider:
    """API-Sports configuré. La clé n'existe que côté serveur (règle 1).

    `timeout` et `retry_waits` : délai d'une requête et attentes avant chaque nouvel essai d'une
    connexion coupée. Une tâche dont le travail en base ne doit jamais attendre le fournisseur
    (recalcul H-45, règlement, rattrapage au démarrage) prend un délai court et aucun nouvel
    essai.
    """
    # Une variable vide dans .env donne une chaîne vide, pas None : même refus.
    if settings.api_sports_key is None or not settings.api_sports_key.get_secret_value().strip():
        raise RuntimeError("API_SPORTS_KEY n'est pas défini")
    plan = Plan(settings.api_sports_plan.lower())
    quota = QuotaGuard(
        sessions,
        ApiSportsProvider.name,
        default_limit=settings.api_sports_daily_limit or API_SPORTS_DEFAULT_DAILY_LIMIT[plan.value],
        reserve_fraction=settings.provider_quota_reserve,
    )
    base_url = settings.api_sports_base_url or API_SPORTS_BASE_URL
    media_url = settings.api_sports_media_url or API_SPORTS_MEDIA_URL
    if (base_url, media_url) != (API_SPORTS_BASE_URL, API_SPORTS_MEDIA_URL):
        # répétition locale seulement (simulateur du plan Pro) : visible dans les journaux
        log.warning("api_sports : hôtes remplacés (%s, %s)", base_url, media_url)
    return ApiSportsProvider(
        settings.api_sports_key,
        store=RawPayloadStore(sessions),
        quota=quota,
        plan=plan,
        base_url=base_url,
        media_url=media_url,
        timeout=timeout,
        retry_waits=retry_waits,
    )
