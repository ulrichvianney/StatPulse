"""Fournisseur API-Sports : cache, quota, plans, réseau, secrets. Aucun appel réseau (respx)."""

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
import respx
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from statpulse_core.models import ProviderQuota, RawPayload
from statpulse_core.settings import Settings
from statpulse_providers import (
    ApiSportsError,
    ApiSportsProvider,
    NetworkFailure,
    Plan,
    PlanLimitError,
    QuotaExceeded,
    QuotaGuard,
    RateLimited,
    RawPayloadStore,
    build_api_sports,
)
from statpulse_providers.cache import has_errors, normalize_params, params_hash

BASE = "https://v3.football.api-sports.io"
KEY = "cle-de-test-ne-doit-jamais-fuiter"
FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))
    return data


class Env:
    def __init__(self, engine: AsyncEngine, provider: ApiSportsProvider, sleeps: list[float]):
        self.engine = engine
        self.provider = provider
        self.sleeps = sleeps
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def payload_count(self) -> int:
        async with self.sessions() as s:
            return int(await s.scalar(select(func.count()).select_from(RawPayload)) or 0)

    async def quota(self) -> ProviderQuota | None:
        async with self.sessions() as s:
            return (await s.execute(select(ProviderQuota))).scalar_one_or_none()


@pytest_asyncio.fixture
async def make_env(
    migrated: tuple[AsyncEngine, str],
) -> AsyncIterator[Callable[..., Awaitable[Env]]]:
    engine, _ = migrated
    created: list[ApiSportsProvider] = []

    async def _make(plan: Plan = Plan.FREE, limit: int = 100) -> Env:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        sleeps: list[float] = []

        async def fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)

        provider = ApiSportsProvider(
            SecretStr(KEY),
            store=RawPayloadStore(sessions),
            quota=QuotaGuard(sessions, "api_sports", default_limit=limit, reserve_fraction=0.05),
            plan=plan,
            http=httpx.AsyncClient(base_url=BASE),
            sleep=fake_sleep,
        )
        created.append(provider)
        return Env(engine, provider, sleeps)

    yield _make
    for p in created:
        await p.aclose()


@pytest.fixture
def api() -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        yield router


# --- cache et erreurs -----------------------------------------------------------------


async def test_error_response_is_never_cached(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    route = api.get("/fixtures").mock(
        return_value=httpx.Response(200, json=load("error_token.json"))
    )
    for _ in range(2):
        with pytest.raises(ApiSportsError):
            await env.provider.fixtures(league=39, season=2024)
    assert route.call_count == 2  # rien en cache : le deuxième appel repart sur le réseau
    assert await env.payload_count() == 0


async def test_error_list_form_is_also_an_error() -> None:
    assert has_errors({"errors": ["quelque chose"]})
    assert has_errors({"errors": {"x": "y"}})
    assert not has_errors({"errors": []})
    assert not has_errors({"errors": {}})
    assert not has_errors({"response": []})


async def test_success_is_cached_and_not_recounted(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    route = api.get("/fixtures").mock(
        return_value=httpx.Response(
            200, json=load("fixtures_ok.json"), headers={"x-ratelimit-requests-remaining": "87"}
        )
    )
    first = await env.provider.fixtures(league=39, season=2024)
    second = await env.provider.fixtures(season=2024, league=39)  # ordre des paramètres sans effet
    assert first == second
    assert route.call_count == 1
    assert await env.payload_count() == 1
    quota = await env.quota()
    assert quota is not None
    assert (quota.calls_counted, quota.last_remaining) == (1, 87)


async def test_stale_cache_entry_is_replaced(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    params = normalize_params({"league": 39, "season": 2024})
    old = datetime.now(UTC) - timedelta(days=2)
    async with env.engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO raw_payloads (provider, endpoint, params, params_hash, body, status,"
                " fetched_at) VALUES ('api_sports', '/fixtures', '{}', :h, '{\"errors\": [],"
                ' "response": []}\', 200, :t)'
            ),
            {"h": params_hash("api_sports", "/fixtures", params), "t": old},
        )
    route = api.get("/fixtures").mock(
        return_value=httpx.Response(200, json=load("fixtures_ok.json"))
    )
    await env.provider.fixtures(league=39, season=2024)  # sans max_age : le cache fait foi
    assert route.call_count == 0
    await env.provider.fixtures(league=39, season=2024, max_age=timedelta(hours=1))
    assert route.call_count == 1
    assert await env.payload_count() == 1


# --- quota ----------------------------------------------------------------------------


async def _set_quota(env: Env, counted: int, remaining: int | None = None) -> None:
    async with env.engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO provider_quota (provider, day, calls_counted, daily_limit,"
                " last_remaining) VALUES ('api_sports', :d, :c, 100, :r)"
            ),
            {"d": datetime.now(UTC).date(), "c": counted, "r": remaining},
        )


async def test_refuses_to_call_under_reserve(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    await _set_quota(env, counted=95)  # reste 5 = réserve (5 % de 100)
    route = api.get("/fixtures").mock(
        return_value=httpx.Response(200, json=load("fixtures_ok.json"))
    )
    with pytest.raises(QuotaExceeded):
        await env.provider.fixtures(league=39, season=2024)
    assert route.call_count == 0


async def test_allows_call_above_reserve(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    await _set_quota(env, counted=94)  # reste 6 > réserve
    api.get("/fixtures").mock(return_value=httpx.Response(200, json=load("fixtures_ok.json")))
    await env.provider.fixtures(league=39, season=2024)


async def test_guard_takes_the_lowest_of_both_counters(
    make_env: Any, api: respx.MockRouter
) -> None:
    env: Env = await make_env()
    await _set_quota(env, counted=10, remaining=3)  # en-tête plus bas que notre compteur
    route = api.get("/fixtures").mock(
        return_value=httpx.Response(200, json=load("fixtures_ok.json"))
    )
    with pytest.raises(QuotaExceeded):
        await env.provider.fixtures(league=39, season=2024)
    assert route.call_count == 0


async def test_cache_hit_works_even_when_quota_is_exhausted(
    make_env: Any, api: respx.MockRouter
) -> None:
    env: Env = await make_env()
    api.get("/fixtures").mock(return_value=httpx.Response(200, json=load("fixtures_ok.json")))
    await env.provider.fixtures(league=39, season=2024)
    async with env.engine.begin() as conn:
        await conn.execute(text("UPDATE provider_quota SET calls_counted = 100"))
    await env.provider.fixtures(league=39, season=2024)  # servi par le cache : aucune requête


async def test_http_429_marks_quota_exhausted(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    route = api.get("/fixtures").mock(return_value=httpx.Response(429))
    with pytest.raises(QuotaExceeded):
        await env.provider.fixtures(league=39, season=2024)
    with pytest.raises(QuotaExceeded):  # refusé sans appel
        await env.provider.fixtures(league=39, season=2023)
    assert route.call_count == 1
    assert await env.payload_count() == 0


async def test_quota_message_in_200_is_quota_exceeded(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    api.get("/fixtures").mock(return_value=httpx.Response(200, json=load("error_quota.json")))
    with pytest.raises(QuotaExceeded):
        await env.provider.fixtures(league=39, season=2024)
    assert await env.payload_count() == 0


async def test_per_minute_limit_is_rate_limited(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    body = {
        "errors": {"rateLimit": "Too many requests. Your rate limit is 10 requests per minute."}
    }
    api.get("/fixtures").mock(return_value=httpx.Response(200, json=body))
    with pytest.raises(RateLimited):
        await env.provider.fixtures(league=39, season=2024)


# --- plans ----------------------------------------------------------------------------


async def test_free_plan_never_sends_ids_or_other_seasons(
    make_env: Any, api: respx.MockRouter
) -> None:
    env: Env = await make_env(Plan.FREE)
    route = api.get("/fixtures").mock(
        return_value=httpx.Response(200, json=load("fixtures_ok.json"))
    )
    with pytest.raises(PlanLimitError):
        await env.provider.fixtures(ids=[1, 2, 3])
    with pytest.raises(PlanLimitError):
        await env.provider.fixtures(league=39, season=2025)
    with pytest.raises(PlanLimitError):
        await env.provider.injuries(league=39, season=2021)
    assert route.call_count == 0


async def test_free_plan_pages_are_capped_at_three(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env(Plan.FREE)
    route = api.get("/players").mock(
        return_value=httpx.Response(200, json=load("players_page.json"))
    )
    pages = await env.provider.players_all(team=9001, season=2024)  # paging.total = 5
    assert len(pages) == 3
    assert route.call_count == 3
    with pytest.raises(PlanLimitError):
        await env.provider.players(team=9001, season=2024, page=4)
    assert route.call_count == 3


async def test_pro_plan_fetches_all_pages_and_batches_ids(
    make_env: Any, api: respx.MockRouter
) -> None:
    env: Env = await make_env(Plan.PRO, limit=7500)
    players = api.get("/players").mock(
        return_value=httpx.Response(200, json=load("players_page.json"))
    )
    fixtures = api.get("/fixtures").mock(
        return_value=httpx.Response(200, json=load("fixtures_ok.json"))
    )
    assert len(await env.provider.players_all(team=9001, season=2024)) == 5
    assert players.call_count == 5
    await env.provider.fixtures(ids=[1, 2, 3])
    assert fixtures.calls.last.request.url.params["ids"] == "1-2-3"
    with pytest.raises(ValueError, match="1 à 20"):
        await env.provider.fixtures(ids=list(range(21)))


async def test_detect_plan_uses_status_without_cache_or_count(
    make_env: Any, api: respx.MockRouter
) -> None:
    env: Env = await make_env(Plan.FREE)
    api.get("/status").mock(return_value=httpx.Response(200, json=load("status_pro.json")))
    assert await env.provider.detect_plan() is Plan.PRO
    assert await env.payload_count() == 0
    quota = await env.quota()
    assert quota is not None
    assert quota.calls_counted == 0
    api.get("/status").mock(return_value=httpx.Response(200, json=load("status_free.json")))
    assert await env.provider.detect_plan() is Plan.FREE


async def test_refresh_status_adopts_plan_and_daily_limit(
    make_env: Any, api: respx.MockRouter
) -> None:
    env: Env = await make_env(Plan.FREE, limit=100)  # configuration restée sur le plan gratuit
    api.get("/status").mock(return_value=httpx.Response(200, json=load("status_pro.json")))
    status = await env.provider.refresh_status()
    assert (status.plan, status.plan_name, status.active) == (Plan.PRO, "Pro", True)
    assert (status.used_today, status.limit_day) == (12, 7500)
    assert env.provider.plan is Plan.PRO
    quota = await env.quota()
    assert quota is not None
    assert (quota.calls_counted, quota.daily_limit, quota.last_remaining) == (0, 7500, 7488)
    assert await env.provider._quota.remaining() == (7488, 7500)  # noqa: SLF001
    assert "Synthetic" not in repr(status)  # ni nom ni e-mail du titulaire


async def test_inactive_subscription_counts_as_free(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env(Plan.PRO, limit=7500)
    body = load("status_pro.json")
    body["response"]["subscription"]["active"] = False
    api.get("/status").mock(return_value=httpx.Response(200, json=body))
    assert (await env.provider.refresh_status()).plan is Plan.FREE
    with pytest.raises(PlanLimitError):
        await env.provider.fixtures(ids=[1])


@pytest.mark.parametrize("name", [None, "", "  "])
async def test_unknown_plan_name_keeps_the_configured_plan(
    make_env: Any, api: respx.MockRouter, name: str | None
) -> None:
    env: Env = await make_env(Plan.FREE)
    body = load("status_pro.json")
    body["response"]["subscription"]["plan"] = name  # rien ne prouve un plan payant
    api.get("/status").mock(return_value=httpx.Response(200, json=body))
    assert await env.provider.detect_plan() is Plan.FREE
    env.provider.plan = Plan.PRO
    assert await env.provider.detect_plan() is Plan.PRO


async def test_odds_ask_a_single_market(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env(Plan.PRO, limit=7500)
    route = api.get("/odds").mock(
        return_value=httpx.Response(200, json={"errors": [], "response": []})
    )
    await env.provider.odds(fixture=123, bet=1)
    assert dict(route.calls.last.request.url.params) == {"bet": "1", "fixture": "123", "page": "1"}


async def test_status_is_never_blocked_by_the_reserve(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    await _set_quota(env, counted=0, remaining=3)  # reste réel : 3 sur 100, sous la réserve
    fixtures = api.get("/fixtures").mock(
        return_value=httpx.Response(200, json=load("fixtures_ok.json"))
    )
    status = api.get("/status").mock(
        return_value=httpx.Response(
            200, json=load("status_free.json"), headers={"x-ratelimit-requests-remaining": "97"}
        )
    )
    with pytest.raises(QuotaExceeded):
        await env.provider.fixtures(league=39, season=2024)
    assert fixtures.call_count == 0
    await env.provider.status()  # gratuit et source de vérité : toujours autorisé
    assert status.call_count == 1
    quota = await env.quota()
    assert quota is not None
    assert (quota.calls_counted, quota.last_remaining) == (0, 97)  # le compteur local est corrigé
    api.get("/fixtures").mock(return_value=httpx.Response(200, json=load("fixtures_ok.json")))
    await env.provider.fixtures(league=39, season=2024)  # et les appels reprennent


async def test_dates_are_sent_as_iso(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    route = api.get("/fixtures").mock(
        return_value=httpx.Response(200, json=load("fixtures_ok.json"))
    )
    await env.provider.fixtures(on_date=date(2024, 8, 17))
    assert route.calls.last.request.url.params["date"] == "2024-08-17"


# --- réseau ---------------------------------------------------------------------------


async def test_network_cuts_are_retried_with_growing_waits(
    make_env: Any, api: respx.MockRouter
) -> None:
    env: Env = await make_env()
    route = api.get("/fixtures").mock(
        side_effect=[
            httpx.ConnectError("reset"),
            httpx.ReadError("tls"),
            httpx.Response(200, json=load("fixtures_ok.json")),
        ]
    )
    await env.provider.fixtures(league=39, season=2024)
    assert route.call_count == 3
    assert env.sleeps == [10.0, 30.0]
    quota = await env.quota()
    assert quota is not None
    assert quota.calls_counted == 1


async def test_network_failure_after_all_retries(make_env: Any, api: respx.MockRouter) -> None:
    env: Env = await make_env()
    route = api.get("/fixtures").mock(side_effect=httpx.ConnectError("reset"))
    with pytest.raises(NetworkFailure):
        await env.provider.fixtures(league=39, season=2024)
    assert route.call_count == 4
    assert env.sleeps == [10.0, 30.0, 60.0]
    assert await env.payload_count() == 0


async def test_quick_provider_gives_up_at_the_first_cut(
    migrated: tuple[AsyncEngine, str], api: respx.MockRouter
) -> None:
    """Recalcul H-45 et règlement : une requête courte, sans nouvel essai, pour que le travail
    en base n'attende jamais le fournisseur."""
    engine, _ = migrated
    settings = Settings(_env_file=None, api_sports_key=SecretStr(KEY))  # type: ignore[call-arg]
    provider = build_api_sports(settings, async_sessionmaker(engine), timeout=10.0, retry_waits=())
    route = api.get("/fixtures").mock(side_effect=httpx.ConnectError("reset"))
    try:
        assert provider._http.timeout == httpx.Timeout(10.0)
        with pytest.raises(NetworkFailure, match="1 fois"):
            await provider.fixtures(league=39, season=2024)
    finally:
        await provider.aclose()
    assert route.call_count == 1


async def test_fetched_at_is_when_the_answer_came_from_the_provider(
    make_env: Any, api: respx.MockRouter
) -> None:
    env: Env = await make_env(Plan.PRO, limit=7500)
    api.get("/odds").mock(return_value=httpx.Response(200, json={"errors": [], "response": []}))
    params = env.provider.odds_params(123, 1)
    assert await env.provider.fetched_at("/odds", params) is None
    before = datetime.now(UTC)
    await env.provider.odds(fixture=123, bet=1)
    received = await env.provider.fetched_at("/odds", params)
    assert received is not None and abs(received - before) < timedelta(minutes=1)
    await env.provider.odds(fixture=123, bet=1, max_age=timedelta(hours=1))  # du cache
    assert await env.provider.fetched_at("/odds", params) == received


# --- secrets --------------------------------------------------------------------------


async def test_api_key_never_appears_in_logs_or_errors(
    make_env: Any, api: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    env: Env = await make_env()
    api.get("/fixtures").mock(
        side_effect=[
            httpx.ConnectError("reset"),
            httpx.Response(200, json=load("error_token.json")),
        ]
    )
    with pytest.raises(ApiSportsError) as exc:
        await env.provider.fixtures(league=39, season=2024)
    api.get("/players").mock(return_value=httpx.Response(200, json=load("players_page.json")))
    await env.provider.players(team=9001, season=2024)
    api.get("/injuries").mock(return_value=httpx.Response(500))
    with pytest.raises(Exception) as exc2:  # noqa: PT011 - on vérifie seulement le message
        await env.provider.injuries(league=39, season=2024)
    assert KEY not in caplog.text
    assert caplog.text  # des journaux ont bien été produits
    assert KEY not in repr(env.provider) + str(exc.value) + str(exc2.value)


def test_settings_repr_hides_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_SPORTS_KEY", KEY)
    assert KEY not in repr(Settings(_env_file=None))  # type: ignore[call-arg]


@pytest.mark.parametrize("empty", [None, "", "  "])
async def test_build_requires_a_key(
    migrated: tuple[AsyncEngine, str], monkeypatch: pytest.MonkeyPatch, empty: str | None
) -> None:
    engine, _ = migrated
    monkeypatch.delenv("API_SPORTS_KEY", raising=False)
    if empty is not None:
        monkeypatch.setenv("API_SPORTS_KEY", empty)
    sessions = async_sessionmaker(engine)
    with pytest.raises(RuntimeError, match="API_SPORTS_KEY"):
        build_api_sports(Settings(_env_file=None), sessions)  # type: ignore[call-arg]
    settings = Settings(_env_file=None, api_sports_key=SecretStr(KEY))  # type: ignore[call-arg]
    provider = build_api_sports(settings, sessions)
    assert provider.plan is Plan.FREE
    await provider.aclose()


async def test_build_points_at_configured_hosts(migrated: tuple[AsyncEngine, str]) -> None:
    """Répétition locale : le simulateur remplace les deux hôtes ; par défaut, les vrais."""
    engine, _ = migrated
    sessions = async_sessionmaker(engine)
    default = build_api_sports(
        Settings(_env_file=None, api_sports_key=SecretStr(KEY)),  # type: ignore[call-arg]
        sessions,
    )
    assert str(default._http.base_url).rstrip("/") == "https://v3.football.api-sports.io"
    assert str(default._media.base_url).rstrip("/") == "https://media.api-sports.io"
    await default.aclose()
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        api_sports_key=SecretStr(KEY),
        api_sports_base_url="http://mock-api-sports:8080/",
        api_sports_media_url="http://mock-api-sports:8080",
    )
    mocked = build_api_sports(settings, sessions)
    assert str(mocked._http.base_url).rstrip("/") == "http://mock-api-sports:8080"
    assert str(mocked._media.base_url).rstrip("/") == "http://mock-api-sports:8080"
    await mocked.aclose()


@pytest.mark.parametrize(
    "url", ["ftp://example.org", "mock-api-sports:8080", "https://u:p@example.org", "http://x/?a=1"]
)
def test_configured_hosts_must_be_plain_http_urls(url: str) -> None:
    with pytest.raises(ValueError, match="adresse http"):
        Settings(_env_file=None, api_sports_base_url=url)  # type: ignore[call-arg]
