"""Connecteurs de données : cache brut, garde-fou de quota, fournisseurs."""

from statpulse_providers.api_sports import AccountStatus, ApiSportsProvider, Plan
from statpulse_providers.base import Provider
from statpulse_providers.cache import RawPayloadStore
from statpulse_providers.errors import (
    ApiSportsError,
    NetworkFailure,
    PlanLimitError,
    ProviderError,
    QuotaExceeded,
    RateLimited,
)
from statpulse_providers.factory import build_api_sports
from statpulse_providers.media import MediaFile, check_png
from statpulse_providers.quota import QuotaGuard

__all__ = [
    "AccountStatus",
    "ApiSportsError",
    "ApiSportsProvider",
    "MediaFile",
    "NetworkFailure",
    "Plan",
    "PlanLimitError",
    "Provider",
    "ProviderError",
    "QuotaExceeded",
    "QuotaGuard",
    "RateLimited",
    "RawPayloadStore",
    "build_api_sports",
    "check_png",
]
