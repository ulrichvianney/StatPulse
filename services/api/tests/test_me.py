"""Réglages du compte : appareils, préférences, matchs suivis, jeu responsable (ADR 0011)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest_asyncio
from engine_db_support import load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_api.main import create_app
from statpulse_api.runtime import MemoryStore
from statpulse_core.models import Device, Fixture, FollowedFixture, ResponsibleGaming
from statpulse_core.settings import Settings

ADULT = (date.today() - timedelta(days=365 * 30)).isoformat()


def settings() -> Settings:
    values: dict[str, Any] = {
        "database_url": None,
        "redis_url": None,
        "jwt_secret": "j" * 48,
        "auth_rate_limit_per_minute": 1000,
    }
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


async def _register(client: httpx.AsyncClient, email: str = "a@example.com") -> dict[str, str]:
    r = await client.post(
        "/v1/auth/register",
        json={"email": email, "password": "un-mot-de-passe", "birth_date": ADULT, "country": "FR"},
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


TOKEN = "ExponentPushToken[abcdefghij0123456789]"
DEVICE = {"expo_token": TOKEN, "platform": "android", "locale": "fr", "timezone": "Europe/Paris"}


@pytest_asyncio.fixture
async def api(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> AsyncIterator[tuple[httpx.AsyncClient, AsyncEngine]]:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref, before=datetime(2024, 9, 1, tzinfo=UTC))
    app = create_app(
        engine=engine,
        mode="normal",
        settings=settings(),
        store=MemoryStore(),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client, engine


async def _count(engine: AsyncEngine, model: Any) -> int:
    async with AsyncSession(engine) as session:
        return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


async def test_settings_require_an_account(api: tuple[httpx.AsyncClient, AsyncEngine]) -> None:
    client, _ = api
    for method, path in (
        ("GET", "/v1/me/notifications"),
        ("GET", "/v1/me/responsible-gaming"),
        ("GET", "/v1/me/follows"),
        ("POST", "/v1/me/devices"),
    ):
        assert (await client.request(method, path, json=DEVICE)).status_code == 401


async def test_devices_are_validated_and_move_with_the_last_account(
    api: tuple[httpx.AsyncClient, AsyncEngine],
) -> None:
    client, engine = api
    alice = await _register(client, "alice@example.com")
    bob = await _register(client, "bob@example.com")
    bad_token = await client.post(
        "/v1/me/devices", json={**DEVICE, "expo_token": "x" * 20}, headers=alice
    )
    assert bad_token.status_code == 422
    bad_zone = await client.post(
        "/v1/me/devices", json={**DEVICE, "timezone": "Mars/Olympus"}, headers=alice
    )
    assert bad_zone.status_code == 422
    assert (await client.post("/v1/me/devices", json=DEVICE, headers=alice)).status_code == 200
    # même téléphone, autre compte : l'appareil passe au dernier compte connecté
    moved = await client.post("/v1/me/devices", json={**DEVICE, "locale": "en"}, headers=bob)
    assert moved.status_code == 200 and moved.json()["locale"] == "en"
    assert await _count(engine, Device) == 1
    gone = await client.request(
        "DELETE", "/v1/me/devices", json={"expo_token": TOKEN}, headers=alice
    )
    assert gone.status_code == 204 and await _count(engine, Device) == 1  # pas l'appareil d'Alice
    await client.request("DELETE", "/v1/me/devices", json={"expo_token": TOKEN}, headers=bob)
    assert await _count(engine, Device) == 0


async def test_preferences_and_follows(api: tuple[httpx.AsyncClient, AsyncEngine]) -> None:
    client, engine = api
    me = await _register(client)
    defaults = (await client.get("/v1/me/notifications", headers=me)).json()
    assert defaults == {"followed_updates": True, "new_predictions": False}
    wanted = {"followed_updates": False, "new_predictions": True}
    assert (await client.put("/v1/me/notifications", json=wanted, headers=me)).json() == wanted
    assert (await client.get("/v1/me/notifications", headers=me)).json() == wanted

    async with AsyncSession(engine) as session:
        fixture_id = (await session.execute(select(Fixture.id).limit(1))).scalar_one()
    assert (await client.put("/v1/me/follows/999999999", headers=me)).status_code == 404
    assert (await client.put(f"/v1/me/follows/{fixture_id}", headers=me)).status_code == 204
    assert (await client.put(f"/v1/me/follows/{fixture_id}", headers=me)).status_code == 204
    assert (await client.get("/v1/me/follows", headers=me)).json() == {"fixture_ids": [fixture_id]}
    assert (await client.delete(f"/v1/me/follows/{fixture_id}", headers=me)).status_code == 204
    assert (await client.get("/v1/me/follows", headers=me)).json() == {"fixture_ids": []}


async def test_pause_can_be_extended_never_shortened(
    api: tuple[httpx.AsyncClient, AsyncEngine],
) -> None:
    client, engine = api
    me = await _register(client)
    path = "/v1/me/responsible-gaming"
    assert (await client.get(path, headers=me)).json() == {
        "daily_notification_cap": 3,
        "paused_until": None,
        "paused": False,
    }
    assert (
        await client.put(path, json={"daily_notification_cap": 11}, headers=me)
    ).status_code == 422
    soon = datetime.now(UTC) + timedelta(days=7)
    too_far = datetime.now(UTC) + timedelta(days=400)
    for bad in (datetime.now(UTC) - timedelta(hours=1), too_far):
        r = await client.put(
            path, json={"daily_notification_cap": 2, "paused_until": bad.isoformat()}, headers=me
        )
        assert r.status_code == 422
    paused = await client.put(
        path, json={"daily_notification_cap": 2, "paused_until": soon.isoformat()}, headers=me
    )
    assert paused.status_code == 200 and paused.json()["paused"] is True
    for shorter in (None, (soon - timedelta(days=1)).isoformat()):
        r = await client.put(
            path, json={"daily_notification_cap": 2, "paused_until": shorter}, headers=me
        )
        assert r.status_code == 409
    longer = (soon + timedelta(days=7)).isoformat()
    extended = await client.put(
        path, json={"daily_notification_cap": 0, "paused_until": longer}, headers=me
    )
    assert extended.status_code == 200 and extended.json()["daily_notification_cap"] == 0
    # suppression du compte : réglages, appareils et suivis partent avec lui
    await client.post("/v1/me/devices", json=DEVICE, headers=me)
    assert (await client.delete("/v1/me", headers=me)).status_code == 204
    for model in (ResponsibleGaming, Device, FollowedFixture):
        assert await _count(engine, model) == 0
