"""Configuration de l'application, lue depuis l'environnement (pydantic-settings).

Aucun secret n'a de valeur par défaut : ils viennent de l'environnement ou du
fichier `.env` local, jamais du dépôt.
"""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    database_url: str | None = None
    redis_url: str | None = None
    jwt_secret: SecretStr | None = None
    api_sports_key: SecretStr | None = None
    revenuecat_webhook_secret: SecretStr | None = None
    # API-Sports : plan (« free » ou « pro »), limite du jour (sinon lue via /status)
    # et part de la limite gardée en réserve (le client refuse d'appeler en dessous).
    api_sports_plan: str = "free"
    api_sports_daily_limit: int | None = None
    provider_quota_reserve: float = 0.05


@lru_cache
def get_settings() -> Settings:
    return Settings()
