"""Construction d'un fournisseur à partir de la configuration."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core.settings import Settings
from statpulse_providers.api_sports import ApiSportsProvider, Plan
from statpulse_providers.cache import RawPayloadStore
from statpulse_providers.config import API_SPORTS_DEFAULT_DAILY_LIMIT
from statpulse_providers.quota import QuotaGuard


def build_api_sports(
    settings: Settings, sessions: async_sessionmaker[AsyncSession]
) -> ApiSportsProvider:
    """API-Sports configuré. La clé n'existe que côté serveur (règle 1)."""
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
    return ApiSportsProvider(
        settings.api_sports_key, store=RawPayloadStore(sessions), quota=quota, plan=plan
    )
