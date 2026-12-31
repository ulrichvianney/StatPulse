from typing import Any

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


def test_launch_countries_are_validated_and_normalized() -> None:
    from pydantic import ValidationError

    from statpulse_core.countries import ISO_3166_ALPHA2, country_allowed, parse_countries

    assert len(ISO_3166_ALPHA2) == 249
    s = Settings(_env_file=None, launch_countries=" ci,SN , cm,CI")  # type: ignore[call-arg]
    assert s.launch_countries == "CI,SN,CM" and s.launch_country_list == ("CI", "SN", "CM")
    assert Settings(_env_file=None).launch_country_list == ()  # type: ignore[call-arg]
    for bad in ("CI,XX", "FRA", "C1"):
        with pytest.raises(ValidationError, match="LAUNCH_COUNTRIES"):
            Settings(_env_file=None, launch_countries=bad)  # type: ignore[call-arg]
    assert parse_countries("") == ()
    assert country_allowed("FR", ()) and country_allowed("sn", ("CI", "SN"))
    assert not country_allowed("FR", ("CI", "SN"))


def test_replaced_provider_hosts_are_refused_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """La clé API-Sports ne part en production que vers les vrais hôtes, sauf répétition locale
    déclarée (STATPULSE_REHEARSAL)."""
    hosts = ("API_SPORTS_BASE_URL", "API_SPORTS_MEDIA_URL", "LEDGER_PUBLISH_API_URL")
    for name in ("STATPULSE_REHEARSAL", *hosts):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STATPULSE_MODE", "production")
    assert Settings(_env_file=None).statpulse_production  # type: ignore[call-arg]
    for name in hosts:
        monkeypatch.setenv(name, "http://mock-api-sports:8080")
        with pytest.raises(ValueError, match="interdits en production"):
            Settings(_env_file=None)  # type: ignore[call-arg]
        monkeypatch.delenv(name)
    monkeypatch.setenv("API_SPORTS_BASE_URL", "http://mock-api-sports:8080")
    monkeypatch.setenv("STATPULSE_REHEARSAL", "true")
    rehearsal = Settings(_env_file=None)  # type: ignore[call-arg]
    assert rehearsal.api_sports_base_url == "http://mock-api-sports:8080"
    monkeypatch.setenv("STATPULSE_MODE", "normal")
    monkeypatch.delenv("STATPULSE_REHEARSAL")
    assert Settings(_env_file=None).api_sports_base_url  # type: ignore[call-arg]


def test_server_role_is_production_or_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sur le serveur (ADR 0020), le mode est démo ou production, jamais le mode normal du
    poste ; la démo garde les achats en test (APP_ENV différent de production)."""
    from pydantic import ValidationError

    for name in ("STATPULSE_REHEARSAL", "API_SPORTS_BASE_URL", "APP_ENV", "STATPULSE_MODE"):
        monkeypatch.delenv(name, raising=False)

    def make(**values: Any) -> Settings:
        return Settings(_env_file=None, **values)  # type: ignore[call-arg]

    assert make().server_role is None
    assert make(statpulse_mode="demo").server_role is None  # démo du poste
    production = make(statpulse_mode="production")
    assert production.server_role == "production" and production.statpulse_server
    demo = make(statpulse_mode="demo", statpulse_server=True, app_env="beta")
    assert demo.server_role == "demo" and not demo.statpulse_production
    with pytest.raises(ValidationError, match="demo ou production"):
        make(statpulse_server=True)
    with pytest.raises(ValidationError, match="APP_ENV=production"):
        make(statpulse_mode="demo", statpulse_server=True, app_env=" Production ")
    assert make(statpulse_mode="production", app_env="production").server_role == "production"
    # la clé API-Sports de la démonstration est réelle : vrais hôtes seulement, comme en production
    with pytest.raises(ValidationError, match="interdits en production"):
        make(statpulse_mode="demo", statpulse_server=True, api_sports_base_url="http://mock:8080")
    assert make(
        statpulse_mode="demo",
        statpulse_server=True,
        statpulse_rehearsal=True,
        api_sports_base_url="http://mock:8080",
    ).api_sports_base_url
