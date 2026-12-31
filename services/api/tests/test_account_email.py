"""Liens par e-mail : suppression du compte depuis le site et mot de passe oublié.

Faux expéditeur (`OutboxMailer`), aucun envoi réel ; voir docs/adr/0014-e-mails-transactionnels.md.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_api import auth
from statpulse_api.main import create_app
from statpulse_api.runtime import MemoryStore, Runtime, _limit
from statpulse_core.clock import real_now
from statpulse_core.models import AccountDeletion, AuthIdentity, EmailToken, RefreshToken, User
from statpulse_core.settings import Settings
from statpulse_providers.mailer import OutboxMailer

APP = "app.statpulseafro.mobile.preview"


class Revoker:
    """Faux Sign in with Apple : garde les révocations demandées (aucun appel à Apple)."""

    configured = True

    def __init__(self) -> None:
        self.revoked: list[tuple[str, str]] = []

    async def exchange(self, client_id: str, code: str) -> str:
        raise AssertionError("aucun échange attendu")

    async def revoke(self, client_id: str, refresh_token: str) -> None:
        self.revoked.append((client_id, refresh_token))


ADULT = (date.today() - timedelta(days=365 * 30)).isoformat()
SITE = "https://statpulse.example"
HASH_KEY = "h" * 40


def settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "database_url": None,
        "redis_url": None,
        "jwt_secret": "j" * 48,
        "auth_rate_limit_per_minute": 1000,
        **overrides,
    }
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


async def _register(client: httpx.AsyncClient, email: str) -> dict[str, Any]:
    r = await client.post(
        "/v1/auth/register",
        json={"email": email, "password": "un-mot-de-passe", "birth_date": ADULT, "country": "FR"},
    )
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    return body


def _bearer(tokens: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


class MailVerifier:
    """`ok:<sub>:<email>` : identité Apple/Google avec une adresse vérifiée."""

    async def verify(self, provider: auth.Provider, token: str) -> auth.Identity:
        _, sub, email = token.split(":", 2)
        return auth.Identity(provider, sub, email or None)


Api = tuple[httpx.AsyncClient, AsyncEngine, OutboxMailer]


def _app(
    engine: AsyncEngine | None, outbox: OutboxMailer, apple: Any = None, **overrides: Any
) -> Any:
    base = {"site_url": SITE, "email_hash_key": HASH_KEY, **overrides}
    return create_app(
        engine=engine,
        mode="normal",
        settings=settings(**base),
        store=MemoryStore(),
        verifier=MailVerifier(),
        mailer=outbox,
        apple=apple,
    )


@pytest_asyncio.fixture
async def api(migrated: tuple[AsyncEngine, str]) -> AsyncIterator[Api]:
    engine, _ = migrated
    outbox = OutboxMailer()
    app = _app(engine, outbox)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client, engine, outbox


def _token(outbox: OutboxMailer, page: str) -> str:
    match = re.search(rf"{re.escape(SITE)}/(fr|en)/{page}\?token=(\S+)", outbox.sent[-1].text)
    assert match, outbox.sent[-1].text
    return match.group(2)


async def _ask(client: httpx.AsyncClient, path: str, email: str, locale: str = "fr") -> None:
    r = await client.post(path, json={"email": email, "locale": locale})
    assert r.status_code == 202, r.text
    assert r.json()["message"].startswith("Si un compte correspond")


async def test_web_deletion_of_an_email_account(api: Api) -> None:
    client, engine, outbox = api
    tokens = await _register(client, "web@example.com")
    await _ask(client, "/v1/account/deletion-request", "nobody@example.com")
    assert outbox.sent == []  # même réponse, aucun e-mail
    await _ask(client, "/v1/account/deletion-request", "Web@Example.com", "en")
    [mail] = outbox.sent
    assert mail.to == "web@example.com" and "confirm your account deletion" in mail.subject
    token = _token(outbox, "account-deletion/confirm")
    async with AsyncSession(engine) as session:  # seule l'empreinte du jeton est stockée
        [row] = (await session.execute(select(EmailToken))).scalars()
        assert row.token_hash != token and token not in row.token_hash
    # mauvais usage : un lien de suppression ne change pas un mot de passe
    wrong = await client.post(
        "/v1/auth/password-reset", json={"token": token, "password": "x" * 12}
    )
    assert wrong.status_code == 410
    assert (
        await client.post("/v1/account/deletion-confirm", json={"token": token})
    ).status_code == 204
    again = await client.post("/v1/account/deletion-confirm", json={"token": token})
    assert again.status_code == 410  # usage unique (le compte n'existe plus)
    assert (await client.get("/v1/me", headers=_bearer(tokens))).status_code == 401
    async with AsyncSession(engine) as session:
        assert (await session.execute(select(func.count()).select_from(User))).scalar() == 0
        assert (await session.execute(select(func.count()).select_from(EmailToken))).scalar() == 0
        [trace] = (await session.execute(select(AccountDeletion))).scalars()
        assert trace.source == "web"


async def test_web_deletion_revokes_the_apple_authorization(
    migrated: tuple[AsyncEngine, str],
) -> None:
    engine, _ = migrated
    outbox, apple = OutboxMailer(), Revoker()
    app = _app(engine, outbox, apple=apple)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        r = await client.post(
            "/v1/auth/apple",
            json={"id_token": "ok:a-1:apple@example.com", "birth_date": ADULT, "country": "SN"},
        )
        assert r.status_code == 200, r.text
        async with AsyncSession(engine) as session:
            await session.execute(
                update(AuthIdentity).values(apple_refresh_token="r-web", apple_client_id=APP)
            )
            await session.commit()
        await _ask(client, "/v1/account/deletion-request", "apple@example.com")
        token = _token(outbox, "account-deletion/confirm")
        r = await client.post("/v1/account/deletion-confirm", json={"token": token})
        assert r.status_code == 204
    assert apple.revoked == [(APP, "r-web")]


async def test_web_deletion_of_a_social_account_uses_the_email_hash(api: Api) -> None:
    client, engine, outbox = api
    r = await client.post(
        "/v1/auth/google",
        json={"id_token": "ok:g-1:Social@Example.com", "birth_date": ADULT, "country": "SN"},
    )
    assert r.status_code == 200, r.text
    async with AsyncSession(engine) as session:
        [identity] = (await session.execute(select(AuthIdentity))).scalars()
        assert identity.email_hash == auth.email_hash(
            "social@example.com", settings(email_hash_key=HASH_KEY)
        )
        assert "social" not in (identity.email_hash or "")
        user = await session.get(User, identity.user_id)
        assert user is not None and user.email is None  # jamais l'adresse en clair
    await _ask(client, "/v1/account/deletion-request", "social@example.com")
    assert outbox.sent[-1].to == "social@example.com"
    token = _token(outbox, "account-deletion/confirm")
    # moins d'une minute après : pas de nouveau lien (le lien reçu reste valable)
    await _ask(client, "/v1/account/deletion-request", "social@example.com")
    assert len(outbox.sent) == 1
    # plus tard, un nouveau lien remplace le précédent
    async with AsyncSession(engine) as session:
        await session.execute(
            update(EmailToken).values(created_at=real_now() - timedelta(minutes=2))
        )
        await session.commit()
    await _ask(client, "/v1/account/deletion-request", "social@example.com")
    assert len(outbox.sent) == 2
    newer = _token(outbox, "account-deletion/confirm")
    assert (
        await client.post("/v1/account/deletion-confirm", json={"token": token})
    ).status_code == 410
    assert (
        await client.post("/v1/account/deletion-confirm", json={"token": newer})
    ).status_code == 204
    # le mot de passe oublié ne concerne que les comptes e-mail
    await _ask(client, "/v1/auth/password-reset-request", "social@example.com")
    assert len(outbox.sent) == 2


async def test_password_reset_revokes_sessions_and_expires(api: Api) -> None:
    client, engine, outbox = api
    tokens = await _register(client, "reset@example.com")
    await _ask(client, "/v1/auth/password-reset-request", "reset@example.com")
    token = _token(outbox, "reset-password")
    short = await client.post("/v1/auth/password-reset", json={"token": token, "password": "court"})
    assert short.status_code == 422
    ok = await client.post(
        "/v1/auth/password-reset", json={"token": token, "password": "nouveau-mot-de-passe"}
    )
    assert ok.status_code == 204
    reuse = await client.post(
        "/v1/auth/password-reset", json={"token": token, "password": "encore-un-autre-mdp"}
    )
    assert reuse.status_code == 410
    refreshed = await client.post(
        "/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refreshed.status_code == 401  # tous les appareils déconnectés
    old = {"email": "reset@example.com", "password": "un-mot-de-passe"}
    assert (await client.post("/v1/auth/login", json=old)).status_code == 401
    new = {"email": "reset@example.com", "password": "nouveau-mot-de-passe"}
    assert (await client.post("/v1/auth/login", json=new)).status_code == 200
    async with AsyncSession(engine) as session:
        alive = (
            select(func.count()).select_from(RefreshToken).where(RefreshToken.revoked_at.is_(None))
        )
        assert (await session.execute(alive)).scalar() == 1  # seule la nouvelle connexion
    # lien expiré
    await _ask(client, "/v1/auth/password-reset-request", "reset@example.com")
    expired = _token(outbox, "reset-password")
    async with AsyncSession(engine) as session:
        await session.execute(
            update(EmailToken).values(expires_at=real_now() - timedelta(seconds=1))
        )
        await session.commit()
    late = await client.post(
        "/v1/auth/password-reset", json={"token": expired, "password": "nouveau-mot-de-passe-2"}
    )
    assert late.status_code == 410


async def test_requests_are_rate_limited_per_address_and_need_site_url(
    migrated: tuple[AsyncEngine, str],
) -> None:
    engine, _ = migrated
    outbox = OutboxMailer()
    body = {"email": "nobody@example.com"}
    for app, path, expected in (
        (_app(engine, outbox), "/v1/auth/password-reset-request", [202, 202, 202, 429]),
        (_app(engine, outbox, site_url=""), "/v1/auth/password-reset-request", [503]),
        # sans clé d'empreinte, aucun compte Apple/Google ne serait retrouvé : 503 explicite
        (_app(engine, outbox, email_hash_key=None), "/v1/account/deletion-request", [503]),
    ):
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://t"
            ) as client,
        ):
            codes = [(await client.post(path, json=body)).status_code for _ in expected]
        # 3 demandes par minute et par adresse ; sans SITE_URL, 503 avant toute recherche
        assert codes == expected


async def test_hourly_limit_per_address() -> None:
    rt = Runtime(engine=None, mode="normal", store=MemoryStore(), settings=settings())
    for _ in range(6):
        await _limit(rt, "rl-mail-h:x", 6, window_seconds=3600)
    with pytest.raises(HTTPException) as exc:
        await _limit(rt, "rl-mail-h:x", 6, window_seconds=3600)
    headers = exc.value.headers or {}
    assert exc.value.status_code == 429 and int(headers["Retry-After"]) <= 3600


# --------------------------------------------------------------------------- sans base


async def test_cors_allows_only_the_site() -> None:
    app = _app(None, OutboxMailer())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        headers = {"Origin": SITE, "Access-Control-Request-Method": "POST"}
        ok = await c.options("/v1/account/deletion-request", headers=headers)
        assert ok.headers.get("access-control-allow-origin") == SITE
        other = await c.options(
            "/v1/account/deletion-request",
            headers={**headers, "Origin": "https://evil.example"},
        )
        assert other.headers.get("access-control-allow-origin") is None
    bare = _app(None, OutboxMailer(), site_url="")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=bare), base_url="http://t") as c:
        r = await c.options("/v1/account/deletion-request", headers=headers)
        assert "access-control-allow-origin" not in r.headers


def test_verified_email_and_hash() -> None:
    assert auth.verified_email({"email": "A@b.co", "email_verified": True}) is not None
    assert auth.verified_email({"email": "a@b.co", "email_verified": "true"}) is not None
    assert auth.verified_email({"email": "a@b.co", "email_verified": False}) is None
    assert auth.verified_email({"email": "a@b.co"}) is None
    keyed = settings(email_hash_key=HASH_KEY)
    assert auth.email_hash(" A@B.co ", keyed) == auth.email_hash("a@b.co", keyed)
    assert auth.email_hash("a@b.co", settings()) is None  # sans clé : rien n'est stocké
    assert auth.email_hash("a@b.co", settings(email_hash_key="k" * 40)) != auth.email_hash(
        "a@b.co", keyed
    )
