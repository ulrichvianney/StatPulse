"""Logos des équipes servis par l'API et jours qui comptent des matchs (barre des jours,
calendrier). Images synthétiques seulement (règle 11)."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest_asyncio
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_api.main import create_app
from statpulse_api.runtime import MemoryStore
from statpulse_core.models import Competition, FeatureFlag, Fixture, Season, Team
from statpulse_core.settings import Settings
from statpulse_core.testing import synthetic_png
from statpulse_ingest import logos
from statpulse_providers import check_png

LOGO = synthetic_png(8, 8, (200, 10, 10))
SHA = hashlib.sha256(LOGO).hexdigest()


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"database_url": None, "redis_url": None, "jwt_secret": "j" * 48}
    return Settings(_env_file=None, **{**values, **overrides})  # type: ignore[call-arg]


World = tuple[AsyncEngine, dict[str, int]]


@pytest_asyncio.fixture
async def world(migrated: tuple[AsyncEngine, str]) -> World:
    """Deux compétitions ; Alpha a un logo, Beta n'en a pas."""
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        league = Competition(api_sports_id=39, name="Premier League", kind="league")
        cup = Competition(api_sports_id=2, name="UEFA Champions League", kind="cup")
        session.add_all([league, cup])
        await session.flush()
        seasons = [Season(competition_id=c.id, year=2026) for c in (league, cup)]
        alpha = Team(internal_key="TST:Alpha", name="Alpha")
        beta = Team(internal_key="TST:Beta", name="Beta")
        session.add_all([*seasons, alpha, beta])
        await session.flush()

        def match(api_id: int, kickoff: datetime, comp: Competition, season: Season) -> Fixture:
            return Fixture(
                api_sports_id=api_id,
                competition_id=comp.id,
                season_id=season.id,
                kickoff_at=kickoff,
                status="NS",
                home_team_id=alpha.id,
                away_team_id=beta.id,
                is_neutral=False,
            )

        session.add_all(
            [
                match(1, datetime(2027, 1, 10, 15, tzinfo=UTC), league, seasons[0]),
                match(2, datetime(2027, 1, 10, 17, tzinfo=UTC), league, seasons[0]),
                # 23:30 UTC : le 12 à Lagos (UTC+1), le 11 à UTC
                match(3, datetime(2027, 1, 11, 23, 30, tzinfo=UTC), cup, seasons[1]),
                match(4, datetime(2027, 2, 20, 20, tzinfo=UTC), league, seasons[0]),
            ]
        )
        await logos.store_logo(session, alpha.id, 40, check_png(LOGO))
        await session.flush()
        return engine, {"alpha": alpha.id, "beta": beta.id, "league": league.id}


@pytest_asyncio.fixture
async def client_for() -> AsyncIterator[Any]:
    stack: list[Any] = []

    async def make(engine: AsyncEngine, **overrides: Any) -> httpx.AsyncClient:
        app = create_app(
            engine=engine, mode="normal", settings=_settings(**overrides), store=MemoryStore()
        )
        ctx = app.router.lifespan_context(app)
        await ctx.__aenter__()
        stack.append(ctx)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    yield make
    for ctx in reversed(stack):
        await ctx.__aexit__(None, None, None)


async def _enable(engine: AsyncEngine, enabled: bool = True) -> None:
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(FeatureFlag)
            .where(FeatureFlag.key == logos.TEAM_LOGOS_FLAG)
            .values(enabled=enabled)
        )


# --------------------------------------------------------------------------- jours


async def test_days_with_matches_follow_the_user_time_zone(world: World, client_for: Any) -> None:
    engine, ids = world
    client = await client_for(engine)
    january = {"from": "2027-01-01", "to": "2027-01-31"}
    r = await client.get("/v1/fixtures/days", params={**january, "tz": "UTC"})
    assert r.status_code == 200, r.text
    assert r.json()["data"] == [
        {"day": "2027-01-10", "count": 2},
        {"day": "2027-01-11", "count": 1},
    ]
    lagos = await client.get("/v1/fixtures/days", params={**january, "tz": "Africa/Lagos"})
    assert lagos.json()["data"][-1] == {"day": "2027-01-12", "count": 1}
    league = await client.get("/v1/fixtures/days", params={**january, "competition": ids["league"]})
    assert league.json()["data"] == [{"day": "2027-01-10", "count": 2}]
    # le même nombre que la liste des matchs du jour
    listed = await client.get("/v1/fixtures", params={"date": "2027-01-10", "tz": "UTC"})
    assert listed.json()["page"]["total"] == 2


async def test_days_reject_reversed_or_too_long_periods(world: World, client_for: Any) -> None:
    engine, _ = world
    client = await client_for(engine)
    for params in (
        {"from": "2027-01-31", "to": "2027-01-01"},
        {"from": "2027-01-01", "to": "2027-03-05"},  # 64 jours
        {"from": "2027-01-01"},
        {"from": "2027-01-01", "to": "2027-01-31", "tz": "Mars/Olympus"},
    ):
        assert (await client.get("/v1/fixtures/days", params=params)).status_code == 422
    # 62 jours : accepté ; « days » n'est jamais lu comme un identifiant de match
    ok = await client.get("/v1/fixtures/days", params={"from": "2027-01-01", "to": "2027-03-03"})
    assert ok.status_code == 200 and len(ok.json()["data"]) == 3


# --------------------------------------------------------------------------- logos


async def test_logo_urls_are_versioned_and_the_flag_reaches_the_app(
    world: World, client_for: Any
) -> None:
    engine, ids = world
    client = await client_for(engine)
    r = await client.get("/v1/fixtures", params={"date": "2027-01-10", "tz": "UTC"})
    first = r.json()["data"][0]
    assert first["home"]["logo_url"] == f"/v1/teams/{ids['alpha']}/logo?v={SHA[:12]}"
    assert first["away"]["logo_url"] is None  # Beta : pas de logo
    assert (await client.get("/v1/config")).json()["data"] == {
        "official_lineups": False,
        "team_logos": False,
        "launch_countries": [],  # LAUNCH_COUNTRIES vide : aucun pays bloqué
    }
    await _enable(engine)
    config = await client_for(engine)  # nouveau client : pas de réponse en cache
    assert (await config.get("/v1/config")).json()["data"]["team_logos"] is True


async def test_logo_is_served_only_when_enabled_and_cached_by_version(
    world: World, client_for: Any
) -> None:
    engine, ids = world
    client = await client_for(engine)
    url = f"/v1/teams/{ids['alpha']}/logo"
    assert (await client.get(url)).status_code == 404  # drapeau désactivé partout
    await _enable(engine)

    r = await client.get(url, params={"v": SHA[:12]})
    assert r.status_code == 200
    assert r.content == LOGO and r.headers["content-type"] == "image/png"
    assert r.headers["etag"] == f'"{SHA}"'
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert r.headers["x-content-type-options"] == "nosniff"
    stale = await client.get(url, params={"v": "ancienne"})
    assert stale.headers["cache-control"] == "public, max-age=3600"  # version périmée
    again = await client.get(url, headers={"If-None-Match": f'"{SHA}"'})
    assert again.status_code == 304 and again.content == b""

    assert (await client.get(f"/v1/teams/{ids['beta']}/logo")).status_code == 404
    assert (await client.get("/v1/teams/999999/logo")).status_code == 404
    assert (await client.get("/v1/teams/0/logo")).status_code == 422


async def test_logos_have_their_own_rate_limit(world: World, client_for: Any) -> None:
    engine, ids = world
    await _enable(engine)
    client = await client_for(
        engine, api_rate_limit_per_minute=1, api_media_rate_limit_per_minute=3
    )
    url = f"/v1/teams/{ids['alpha']}/logo"
    codes = [(await client.get(url)).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    # le compteur des routes JSON n'a pas été entamé par les images
    assert (await client.get("/v1/competitions")).status_code == 200
    assert (await client.get("/v1/competitions")).status_code == 429
