"""Sign in with Apple : échange du code d'autorisation et révocation à la suppression du compte.

Apple est remplacé par un transport httpx simulé (client) ou par un faux (API) : aucun appel
réel, aucune clé réelle (clé EC générée pour le test).
"""

from __future__ import annotations

import logging
import urllib.parse
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_api import auth
from statpulse_api.apple import (
    AppleConfigError,
    AppleTokenClient,
    AppleTokenError,
    private_key_pem,
)
from statpulse_api.main import create_app
from statpulse_api.runtime import MemoryStore
from statpulse_core.models import AuthIdentity, User
from statpulse_core.settings import Settings

ADULT = (date.today() - timedelta(days=365 * 30)).isoformat()
KEY = ec.generate_private_key(ec.SECP256R1())
PEM = KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()
BODY = "".join(line for line in PEM.splitlines() if not line.startswith("-----"))
APP = "app.statpulseafro.mobile.preview"


def _pem(key: Any) -> str:
    raw: bytes = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return raw.decode()


def settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "database_url": None,
        "redis_url": None,
        "jwt_secret": "j" * 48,
        "auth_rate_limit_per_minute": 1000,
        "apple_team_id": "TEAM123456",
        "apple_key_id": "KEY1234567",
        "apple_signin_private_key": PEM,
        **overrides,
    }
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


def test_private_key_accepts_pem_one_line_or_body() -> None:
    for raw in (PEM, PEM.replace("\n", "\\n"), BODY, f"  {BODY[:30]} {BODY[30:]}  "):
        assert private_key_pem(raw) == PEM
    with pytest.raises(AppleConfigError):
        private_key_pem("pas une clé !")


@pytest.mark.parametrize(
    "overrides",
    [
        {"apple_signin_private_key": _pem(rsa.generate_private_key(65537, 2048))},
        {"apple_signin_private_key": _pem(ec.generate_private_key(ec.SECP384R1()))},
        {
            "apple_signin_private_key": "-----BEGIN PRIVATE KEY-----"
            "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVoxMjM0NTY3ODkwYWJjZGVmZ2hpamtsbW5vcA=="
            "-----END PRIVATE KEY-----"
        },
        {"apple_auth_url": "http://a:b"},
        {"apple_team_id": ""},
        {"apple_key_id": ""},
    ],
    ids=["rsa", "p384", "base64", "url", "sans-equipe", "sans-identifiant"],
)
async def test_a_wrong_or_partial_key_stops_the_api_at_start(overrides: dict[str, Any]) -> None:
    """Mal saisie, la clé ferait échouer chaque échange : refus au démarrage, sans la citer."""
    conf = settings(**overrides)
    with pytest.raises(AppleConfigError) as info:
        AppleTokenClient(conf)
    raw = conf.apple_signin_private_key
    body = "".join(raw.get_secret_value().split("-----")[2].split()) if raw else ""
    app = create_app(settings=conf, store=MemoryStore())
    with pytest.raises(RuntimeError, match="APPLE_|clé Sign in with Apple") as started:
        async with app.router.lifespan_context(app):
            pass
    for message in (str(info.value), str(started.value)):
        assert not body or body[10:40] not in message  # jamais un extrait de la clé


class Apple:
    """Faux appleid.apple.com : vérifie le client_secret, rend un jeton, garde les appels."""

    def __init__(self, status: int = 200, body: Any = None) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.status = status
        self.body = {"refresh_token": "r-apple", "access_token": "a"} if body is None else body

    def __call__(self, request: httpx.Request) -> httpx.Response:
        form = dict(urllib.parse.parse_qsl(request.content.decode()))
        self.calls.append((request.url.path, form))
        return httpx.Response(self.status, json=self.body)


async def test_exchange_and_revoke_sign_a_client_secret_per_app() -> None:
    fake = Apple()
    client = AppleTokenClient(settings(), transport=httpx.MockTransport(fake))
    assert client.configured
    assert await client.exchange(APP, "code-1") == "r-apple"
    await client.revoke(APP, "r-apple")
    (token_path, token_form), (revoke_path, revoke_form) = fake.calls
    assert token_path == "/auth/token" and revoke_path == "/auth/revoke"
    assert token_form["grant_type"] == "authorization_code" and token_form["code"] == "code-1"
    assert revoke_form["token"] == "r-apple" and revoke_form["token_type_hint"] == "refresh_token"
    for form in (token_form, revoke_form):
        assert form["client_id"] == APP
        secret = form["client_secret"]
        header = jwt.get_unverified_header(secret)
        assert header == {"alg": "ES256", "kid": "KEY1234567", "typ": "JWT"}
        claims = jwt.decode(
            secret, KEY.public_key(), algorithms=["ES256"], audience="https://appleid.apple.com"
        )
        assert claims["iss"] == "TEAM123456" and claims["sub"] == APP
        assert 0 < claims["exp"] - claims["iat"] <= 300


async def test_apple_errors_never_carry_the_code_or_the_token() -> None:
    refused = AppleTokenClient(
        settings(), transport=httpx.MockTransport(Apple(400, {"error": "invalid_grant"}))
    )
    with pytest.raises(AppleTokenError) as info:
        await refused.exchange(APP, "code-secret")
    assert "invalid_grant" in str(info.value) and "code-secret" not in str(info.value)
    odd = AppleTokenClient(
        settings(), transport=httpx.MockTransport(Apple(500, {"error": "<script>"}))
    )
    with pytest.raises(AppleTokenError, match="sans détail"):
        await odd.revoke(APP, "jeton-secret")
    empty = AppleTokenClient(settings(), transport=httpx.MockTransport(Apple(200, {})))
    with pytest.raises(AppleTokenError, match="sans jeton"):
        await empty.exchange(APP, "code")
    listed = AppleTokenClient(settings(), transport=httpx.MockTransport(Apple(200, ["x"])))
    with pytest.raises(AppleTokenError, match="sans jeton"):
        await listed.exchange(APP, "code")

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("injoignable")

    with pytest.raises(AppleTokenError, match="injoignable"):
        await AppleTokenClient(settings(), transport=httpx.MockTransport(down)).revoke(APP, "t")
    unset = AppleTokenClient(
        settings(apple_team_id="", apple_key_id="", apple_signin_private_key=None)
    )
    assert not unset.configured
    with pytest.raises(AppleTokenError, match="non configurée"):
        unset.client_secret(APP)


async def test_a_signature_failure_is_an_apple_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: Any, **kwargs: Any) -> str:
        raise jwt.InvalidKeyError("clé refusée")

    monkeypatch.setattr(jwt, "encode", broken)
    client = AppleTokenClient(settings(), transport=httpx.MockTransport(Apple()))
    with pytest.raises(AppleTokenError, match="client_secret non signé"):
        await client.exchange(APP, "code")


def test_apple_host_replaced_only_in_rehearsal() -> None:
    with pytest.raises(ValueError, match="APPLE_AUTH_URL"):
        settings(
            apple_auth_url="http://10.89.0.40:8093", statpulse_server=True, statpulse_mode="demo"
        )
    assert settings(apple_auth_url="http://localhost:8093").apple_auth_url


class FakeApple:
    def __init__(self, configured: bool = True, fail: bool = False) -> None:
        self.configured = configured
        self.fail = fail
        self.exchanged: list[tuple[str, str]] = []
        self.revoked: list[tuple[str, str]] = []

    async def exchange(self, client_id: str, code: str) -> str:
        if self.fail:
            raise AppleTokenError("Apple a répondu 400 (invalid_grant)")
        self.exchanged.append((client_id, code))
        return f"refresh-{code}"

    async def revoke(self, client_id: str, refresh_token: str) -> None:
        if self.fail:
            raise AppleTokenError("Apple injoignable (ConnectError)")
        self.revoked.append((client_id, refresh_token))


class Verifier:
    """Jeton d'identité factice `ok:<sub>`, reçu par la variante preview."""

    async def verify(self, provider: auth.Provider, token: str) -> auth.Identity:
        if not token.startswith("ok:"):
            raise auth.AuthError("jeton d'identité invalide")
        return auth.Identity(provider, token[3:], audience=APP)


@pytest_asyncio.fixture
async def make_api(
    migrated: tuple[AsyncEngine, str],
) -> AsyncIterator[Any]:
    engine, _ = migrated
    stack: list[Any] = []

    async def make(apple: FakeApple) -> httpx.AsyncClient:
        app = create_app(
            engine=engine,
            mode="normal",
            settings=settings(),
            store=MemoryStore(),
            verifier=Verifier(),
            apple=apple,
        )
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        stack.append((lifespan, client))
        return client

    yield make, engine
    for lifespan, client in reversed(stack):
        await client.aclose()
        await lifespan.__aexit__(None, None, None)


async def _identity(engine: AsyncEngine) -> AuthIdentity:
    async with AsyncSession(engine) as session:
        return (await session.execute(select(AuthIdentity))).scalar_one()


async def test_code_kept_at_sign_in_and_revoked_at_deletion(make_api: Any) -> None:
    make, engine = make_api
    apple = FakeApple()
    client = await make(apple)
    first = {"id_token": "ok:apple-1", "authorization_code": "c1"}
    # profil manquant : refus avant tout échange, le code reste utilisable au second envoi
    r = await client.post("/v1/auth/apple", json=first)
    assert r.status_code == 422 and apple.exchanged == []
    r = await client.post("/v1/auth/apple", json={**first, "birth_date": ADULT, "country": "FR"})
    assert r.status_code == 200, r.text
    row = await _identity(engine)
    assert (row.apple_client_id, row.apple_refresh_token) == (APP, "refresh-c1")
    # connexion suivante : le jeton le plus récent remplace l'ancien ; sans code, il reste
    await client.post("/v1/auth/apple", json={"id_token": "ok:apple-1", "authorization_code": "c2"})
    tokens = (await client.post("/v1/auth/apple", json={"id_token": "ok:apple-1"})).json()
    assert (await _identity(engine)).apple_refresh_token == "refresh-c2"
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert (await client.delete("/v1/me", headers=headers)).status_code == 204
    assert apple.revoked == [(APP, "refresh-c2")]
    async with AsyncSession(engine) as session:
        assert (await session.execute(select(User))).first() is None


async def test_apple_failures_block_neither_sign_in_nor_deletion(
    make_api: Any, caplog: pytest.LogCaptureFixture
) -> None:
    make, engine = make_api
    client = await make(FakeApple(fail=True))
    body = {"id_token": "ok:apple-2", "authorization_code": "secret-code"}
    caplog.set_level(logging.WARNING)
    r = await client.post("/v1/auth/apple", json={**body, "birth_date": ADULT, "country": "FR"})
    assert r.status_code == 200
    assert (await _identity(engine)).apple_refresh_token is None
    # jeton gardé lors d'une connexion où Apple répondait : révocation en échec, suppression faite
    async with AsyncSession(engine) as session:
        row = (await session.execute(select(AuthIdentity))).scalar_one()
        row.apple_refresh_token, row.apple_client_id = "refresh-old", APP
        await session.commit()
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.delete("/v1/me", headers=headers)).status_code == 204
    async with AsyncSession(engine) as session:
        assert (await session.execute(select(User))).first() is None
    logged = caplog.text
    assert "code non échangé" in logged and "autorisation non révoquée" in logged
    assert "secret-code" not in logged and "refresh-old" not in logged


async def test_without_the_apple_key_sign_in_works_without_revocation(
    make_api: Any, caplog: pytest.LogCaptureFixture
) -> None:
    make, engine = make_api
    apple = FakeApple(configured=False)
    client = await make(apple)
    body = {"id_token": "ok:apple-3", "authorization_code": "c", "birth_date": ADULT}
    r = await client.post("/v1/auth/apple", json={**body, "country": "FR"})
    assert r.status_code == 200 and apple.exchanged == []
    assert (await _identity(engine)).apple_refresh_token is None
    # suppression d'un compte Apple sans jeton : faite, et signalée dans le journal
    caplog.set_level(logging.WARNING)
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.delete("/v1/me", headers=headers)).status_code == 204
    assert "compte sans jeton, autorisation non révoquée" in caplog.text
    # Google : le code n'est jamais échangé, même avec la révocation configurée
    apple.configured = True
    r = await client.post(
        "/v1/auth/google", json={**body, "id_token": "ok:google-1", "country": "FR"}
    )
    assert r.status_code == 200 and apple.exchanged == []


async def test_audience_in_a_list_gives_the_app_identifier() -> None:
    private = rsa.generate_private_key(65537, 2048)
    verifier = auth.JwksVerifier(settings(apple_client_ids=APP))

    class Key:
        key = private.public_key()

    class Jwks:
        def get_signing_key_from_jwt(self, token: str) -> Any:
            return Key()

    verifier.clients["apple"] = Jwks()  # type: ignore[assignment]
    now = int(datetime.now(UTC).timestamp())
    claims = {"iss": "https://appleid.apple.com", "sub": "s-1", "iat": now, "exp": now + 600}
    token = jwt.encode({**claims, "aud": ["autre.app", APP]}, private, algorithm="RS256")
    assert (await verifier.verify("apple", token)).audience == APP
