import pytest

from statpulse_core.db import normalize_async_url
from statpulse_core.settings import Settings


def test_secrets_have_no_default(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("JWT_SECRET", "API_SPORTS_KEY", "REVENUECAT_WEBHOOK_SECRET", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.jwt_secret is None
    assert s.api_sports_key is None
    assert s.revenuecat_webhook_secret is None
    assert s.database_url is None


def test_secrets_are_masked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_SPORTS_KEY", "valeur-de-test")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert "valeur-de-test" not in repr(s)
    assert s.api_sports_key is not None
    assert s.api_sports_key.get_secret_value() == "valeur-de-test"


def test_normalize_async_url() -> None:
    assert normalize_async_url("postgresql://u@h/db") == "postgresql+asyncpg://u@h/db"
    assert normalize_async_url("postgres://u@h/db") == "postgresql+asyncpg://u@h/db"
    assert normalize_async_url("postgresql+asyncpg://u@h/db") == "postgresql+asyncpg://u@h/db"
