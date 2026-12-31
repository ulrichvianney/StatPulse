"""Comptes, jetons, connexion Apple/Google, webhooks RevenueCat, suppression de compte.

Les droits VIP ne viennent que des webhooks (règle 4) ; aucune donnée fournisseur réelle.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_api import auth
from statpulse_api.main import create_app
from statpulse_api.runtime import MemoryStore
from statpulse_core import admin_security
from statpulse_core.models import AccountDeletion, RefreshToken, RevenueCatEvent, User
from statpulse_core.settings import Settings

SECRET = "rc-test-secret"
ADULT = (date.today() - timedelta(days=365 * 30)).isoformat()


def settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "database_url": None,
        "redis_url": None,
        "jwt_secret": "j" * 48,
        "revenuecat_webhook_secret": SECRET,
        "auth_rate_limit_per_minute": 1000,
        **overrides,
    }
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


class FakeVerifier:
    """Jeton d'identité factice : `ok:<sub>` est valide, le reste est refusé."""

    async def verify(self, provider: auth.Provider, token: str) -> auth.Identity:
        if not token.startswith("ok:"):
            raise auth.AuthError("jeton d'identité invalide")
        return auth.Identity(provider, token[3:])


@pytest_asyncio.fixture
async def api(migrated: tuple[AsyncEngine, str]) -> AsyncIterator[tuple[httpx.AsyncClient, Any]]:
    engine, _ = migrated
    app = create_app(
        engine=engine,
        mode="normal",
        settings=settings(),
        store=MemoryStore(),
        verifier=FakeVerifier(),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client, engine


async def _register(client: httpx.AsyncClient, email: str = "a@example.com") -> dict[str, Any]:
    r = await client.post(
        "/v1/auth/register",
        json={"email": email, "password": "un-mot-de-passe", "birth_date": ADULT, "country": "FR"},
    )
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    return body


def _bearer(tokens: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _event(
    user: str, kind: str, at: datetime, expires: datetime | None, **extra: Any
) -> dict[str, Any]:
    return {
        "api_version": "1.0",
        "event": {
            "id": extra.pop("id", uuid.uuid4().hex),
            "type": kind,
            "app_user_id": user,
            "entitlement_ids": ["vip"],
            "product_id": "statpulse_vip_monthly",
            "event_timestamp_ms": int(at.timestamp() * 1000),
            "expiration_at_ms": None if expires is None else int(expires.timestamp() * 1000),
            "environment": "PRODUCTION",
            **extra,
        },
    }


async def _hook(
    client: httpx.AsyncClient, body: dict[str, Any], secret: str = SECRET
) -> httpx.Response:
    return await client.post(
        "/v1/webhooks/revenuecat", json=body, headers={"Authorization": f"Bearer {secret}"}
    )


async def test_launch_countries_limit_sign_up_and_are_published(
    migrated: tuple[AsyncEngine, str],
) -> None:
    """Liste d'exemple `CI,SN,CM` (#97) : seuls ces pays s'inscrivent, et /v1/config les publie."""
    engine, _ = migrated
    app = create_app(
        engine=engine,
        mode="normal",
        settings=settings(launch_countries="ci, SN,CM"),
        store=MemoryStore(),
        verifier=FakeVerifier(),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        config = (await client.get("/v1/config")).json()["data"]
        assert config["launch_countries"] == ["CI", "SN", "CM"]
        account = {"password": "un-mot-de-passe", "birth_date": ADULT}
        refused = await client.post(
            "/v1/auth/register", json={**account, "email": "fr@example.com", "country": "FR"}
        )
        assert refused.status_code == 422
        assert refused.json()["detail"]["code"] == "country_not_available"
        assert refused.json()["detail"]["launch_countries"] == ["CI", "SN", "CM"]
        ok = await client.post(
            "/v1/auth/register", json={**account, "email": "sn@example.com", "country": "SN"}
        )
        assert ok.status_code == 201
        # première connexion Apple : même règle
        social = {"id_token": "ok:apple-pays", "birth_date": ADULT}
        r = await client.post("/v1/auth/apple", json={**social, "country": "FR"})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "country_not_available"
        r = await client.post("/v1/auth/apple", json={**social, "country": "CI"})
        assert r.status_code == 200
    async with AsyncSession(engine) as session:
        countries = sorted((await session.execute(select(User.country))).scalars())
    assert countries == ["CI", "SN"]  # aucun compte créé pour le pays refusé


async def test_register_login_and_age_check(api: tuple[httpx.AsyncClient, Any]) -> None:
    client, engine = api
    tokens = await _register(client)
    me = (await client.get("/v1/me", headers=_bearer(tokens))).json()
    assert me["email"] == "a@example.com" and me["vip"] is False
    assert me["providers"] == ["password"] and me["country"] == "FR"
    # e-mail normalisé : doublon refusé
    r = await client.post(
        "/v1/auth/register",
        json={
            "email": "A@Example.com",
            "password": "un-mot-de-passe",
            "birth_date": ADULT,
            "country": "FR",
        },
    )
    assert r.status_code == 409
    minor = (date.today() - timedelta(days=365 * 17)).isoformat()
    r = await client.post(
        "/v1/auth/register",
        json={"email": "b@example.com", "password": "x" * 12, "birth_date": minor, "country": "FR"},
    )
    assert r.status_code == 422
    async with AsyncSession(engine) as session:
        user = (await session.execute(select(User))).scalar_one()
        assert user.password_hash and user.password_hash.startswith("$argon2")
        assert not hasattr(user, "birth_date")  # la date de naissance n'est pas conservée
    ok = await client.post(
        "/v1/auth/login", json={"email": "a@example.com", "password": "un-mot-de-passe"}
    )
    assert ok.status_code == 200
    for email, password in (("a@example.com", "mauvais-mdp"), ("x@example.com", "un-mot-de-passe")):
        r = await client.post("/v1/auth/login", json={"email": email, "password": password})
        assert r.status_code == 401
    assert (await client.get("/v1/me")).status_code == 401
    bad = {"Authorization": "Bearer pas-un-jeton"}
    assert (await client.get("/v1/me", headers=bad)).status_code == 401


async def test_refresh_rotation_and_reuse_detection(api: tuple[httpx.AsyncClient, Any]) -> None:
    client, _ = api
    tokens = await _register(client)
    first = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert first.status_code == 200
    rotated = first.json()
    assert rotated["refresh_token"] != tokens["refresh_token"]
    # rejouer l'ancien jeton = vol présumé : toute la famille est révoquée
    reused = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reused.status_code == 401
    after = await client.post("/v1/auth/refresh", json={"refresh_token": rotated["refresh_token"]})
    assert after.status_code == 401
    # déconnexion : le jeton ne sert plus
    again = await _register(client, "c@example.com")
    assert (
        await client.post("/v1/auth/logout", json={"refresh_token": again["refresh_token"]})
    ).status_code == 204
    r = await client.post("/v1/auth/refresh", json={"refresh_token": again["refresh_token"]})
    assert r.status_code == 401


async def test_social_login_requires_profile_then_reuses_account(
    api: tuple[httpx.AsyncClient, Any],
) -> None:
    client, _ = api
    r = await client.post("/v1/auth/apple", json={"id_token": "ok:apple-sub-1"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "profile_required"
    assert (await client.post("/v1/auth/apple", json={"id_token": "forgé"})).status_code == 401
    created = await client.post(
        "/v1/auth/apple",
        json={"id_token": "ok:apple-sub-1", "birth_date": ADULT, "country": "BE", "locale": "en"},
    )
    assert created.status_code == 200
    again = await client.post("/v1/auth/apple", json={"id_token": "ok:apple-sub-1"})
    me1 = (await client.get("/v1/me", headers=_bearer(created.json()))).json()
    me2 = (await client.get("/v1/me", headers=_bearer(again.json()))).json()
    assert me1["id"] == me2["id"] and me1["providers"] == ["apple"] and me1["email"] is None
    # même sujet chez Google : un autre compte (identités séparées par fournisseur)
    google = await client.post(
        "/v1/auth/google",
        json={"id_token": "ok:apple-sub-1", "birth_date": ADULT, "country": "FR"},
    )
    me3 = (await client.get("/v1/me", headers=_bearer(google.json()))).json()
    assert me3["id"] != me1["id"]


async def test_revenuecat_webhook_is_authenticated_idempotent_and_ordered(
    api: tuple[httpx.AsyncClient, Any],
) -> None:
    client, engine = api
    tokens = await _register(client)
    user = (await client.get("/v1/me", headers=_bearer(tokens))).json()["id"]
    now = datetime.now(UTC) - timedelta(minutes=1)  # événements déjà survenus
    purchase = _event(user, "INITIAL_PURCHASE", now, now + timedelta(days=30), id="evt-1")
    assert (await _hook(client, purchase, secret="faux")).status_code == 401
    assert (await client.post("/v1/webhooks/revenuecat", json=purchase)).status_code == 401
    assert (await _hook(client, purchase)).json()["status"] == "applied"
    assert (await _hook(client, purchase)).json()["status"] == "duplicate"
    me = (await client.get("/v1/me", headers=_bearer(tokens))).json()
    assert me["vip"] is True and me["entitlements"][0]["active"] is True
    # un événement plus ancien que le dernier appliqué ne change rien
    old = _event(user, "EXPIRATION", now - timedelta(hours=1), now - timedelta(hours=1))
    assert (await _hook(client, old)).json()["status"] == "stale"
    assert (await client.get("/v1/me", headers=_bearer(tokens))).json()["vip"] is True
    # expiration plus récente : droit inactif
    expired = _event(user, "EXPIRATION", now + timedelta(seconds=1), None)
    assert (await _hook(client, expired)).json()["status"] == "applied"
    assert (await client.get("/v1/me", headers=_bearer(tokens))).json()["vip"] is False
    # compte inconnu, identifiant anonyme, événement de test : inscrits mais ignorés
    for body in (
        _event(str(uuid.uuid4()), "RENEWAL", now, now + timedelta(days=30)),
        _event("$RCAnonymousID:abc", "RENEWAL", now, now + timedelta(days=30)),
        _event(user, "TEST", now, None),
    ):
        assert (await _hook(client, body)).json()["status"] == "ignored"
    assert (await _hook(client, {"event": {"type": "RENEWAL"}})).status_code == 400
    async with AsyncSession(engine) as session:
        total = (await session.execute(select(func.count()).select_from(RevenueCatEvent))).scalar()
    assert total == 6  # chaque événement reçu est journalisé une fois


async def test_revenuecat_subscription_lifecycle_is_decided_by_the_server(
    api: tuple[httpx.AsyncClient, Any],
) -> None:
    """Parcours complet rejoué (#124) : achat, renouvellement, résiliation qui garde le VIP
    jusqu'à l'échéance, réactivation, changement de formule, incident de paiement en période
    de grâce, expiration, remboursement, restauration sur un autre compte (TRANSFER). L'app
    ne fait que relire /v1/me (règle 4)."""
    client, _ = api
    tokens = await _register(client, "cycle@example.com")
    user = (await client.get("/v1/me", headers=_bearer(tokens))).json()["id"]
    start = datetime.now(UTC) - timedelta(minutes=30)  # événements déjà survenus, dans l'ordre
    step = iter(range(1, 100))

    def at() -> datetime:
        return start + timedelta(seconds=next(step))

    async def send(kind: str, expires: datetime | None, who: str = user, **extra: Any) -> str:
        r = await _hook(client, _event(who, kind, at(), expires, **extra))
        assert r.status_code == 200
        return str(r.json()["status"])

    async def vip(t: dict[str, Any] = tokens) -> tuple[bool, str]:
        me = (await client.get("/v1/me", headers=_bearer(t))).json()
        expires = me["entitlements"][0]["expires_at"] if me["entitlements"] else None
        return me["vip"], expires or ""

    now = datetime.now(UTC)
    week, fortnight, year = (now + timedelta(days=d) for d in (7, 14, 365))
    assert await send("INITIAL_PURCHASE", week, product_id="statpulse_vip_weekly") == "applied"
    assert (await vip())[0] is True
    assert await send("RENEWAL", fortnight, product_id="statpulse_vip_weekly") == "applied"
    assert (await vip())[1].startswith(fortnight.date().isoformat())
    # résiliation : le VIP reste jusqu'à la fin de la période payée
    assert await send("CANCELLATION", fortnight, cancel_reason="UNSUBSCRIBE") == "applied"
    assert (await vip())[0] is True
    assert await send("UNCANCELLATION", fortnight) == "applied"
    # format de RevenueCat : product_id = ancien produit, new_product_id = nouveau
    changed = await send(
        "PRODUCT_CHANGE",
        year,
        product_id="statpulse_vip_weekly",
        new_product_id="statpulse_vip_annual",
    )
    assert changed == "applied"
    assert (await vip())[1].startswith(year.date().isoformat())
    # incident de paiement : droit gardé pendant la période de grâce portée par l'événement
    grace = now + timedelta(days=3)
    assert await send("BILLING_ISSUE", grace, grace_period_expiration_at_ms=None) == "applied"
    assert (await vip())[0] is True
    # incident sans date : jamais « sans expiration », le droit tombe
    assert await send("BILLING_ISSUE", None) == "applied"
    assert (await vip())[0] is False
    # le paiement repasse, puis l'abonnement expire vraiment
    assert await send("RENEWAL", fortnight) == "applied"
    assert (await vip())[0] is True
    assert await send("EXPIRATION", fortnight, expiration_reason="UNSUBSCRIBE") == "applied"
    assert (await vip())[0] is False  # EXPIRATION : immédiate, même avec une date future
    # remboursement : CANCELLATION dont l'expiration est l'instant de l'événement
    assert await send("INITIAL_PURCHASE", week) == "applied"
    refund_at = at()
    refund = _event(user, "CANCELLATION", refund_at, refund_at, cancel_reason="CUSTOMER_SUPPORT")
    assert (await _hook(client, refund)).json()["status"] == "applied"
    assert (await vip())[0] is False

    # restauration sur un autre compte StatPulse : l'achat passe de l'un à l'autre
    assert await send("INITIAL_PURCHASE", year) == "applied"
    other = await _register(client, "autre@example.com")
    other_id = (await client.get("/v1/me", headers=_bearer(other))).json()["id"]
    assert (await vip(other))[0] is False
    transfer = _event(
        user, "TRANSFER", at(), None, transferred_from=[user], transferred_to=[other_id]
    )
    assert (await _hook(client, transfer)).json()["status"] == "applied"
    assert (await vip())[0] is False
    assert (await vip(other))[0] is True


async def test_fake_store_webhooks_drive_the_server_vip(
    api: tuple[httpx.AsyncClient, Any],
) -> None:
    """Les webhooks du faux RevenueCat (tools/rehearsal-standins, faux SDK de l'app en
    développement) sont acceptés par l'API telle quelle : achat, résiliation, restauration sur
    un autre compte, remboursement."""
    from rehearsal_standins.revenuecat import Store

    client, _ = api
    a = await _register(client, "store-a@example.com")
    b = await _register(client, "store-b@example.com")
    ida = (await client.get("/v1/me", headers=_bearer(a))).json()["id"]
    idb = (await client.get("/v1/me", headers=_bearer(b))).json()["id"]
    outbox: list[dict[str, Any]] = []

    def queue(body: dict[str, Any]) -> tuple[int, str]:
        outbox.append(body)  # envoyé ensuite par le client de test (API asynchrone)
        return 200, "en file"

    store = Store(queue)

    async def flush() -> list[str]:
        statuses = [str((await _hook(client, body)).json()["status"]) for body in outbox]
        outbox.clear()
        return statuses

    async def vip(t: dict[str, Any]) -> bool:
        return bool((await client.get("/v1/me", headers=_bearer(t))).json()["vip"])

    store.purchase(ida, "statpulse_vip_monthly")
    assert await flush() == ["applied"] and await vip(a)
    store.act("cancel")
    assert await flush() == ["applied"] and await vip(a)  # jusqu'à la fin de la période
    store.restore(idb)
    assert await flush() == ["applied"]
    assert not await vip(a) and await vip(b)
    store.act("refund")
    assert await flush() == ["applied"] and not await vip(b)
    # achat par un autre compte sur le même téléphone pendant un abonnement actif : transfert,
    # puis changement de formule (product_id = ancien produit, new_product_id = nouveau)
    store.purchase(ida, "statpulse_vip_monthly")
    assert await flush() == ["applied"] and await vip(a)
    store.purchase(idb, "statpulse_vip_annual")
    assert await flush() == ["applied", "applied"]
    assert not await vip(a) and await vip(b)


async def test_sandbox_purchase_never_grants_in_production(migrated: Any) -> None:
    engine, _ = migrated
    app = create_app(
        engine=engine, mode="normal", settings=settings(app_env="production"), store=MemoryStore()
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client,
    ):
        tokens = await _register(client)
        user = (await client.get("/v1/me", headers=_bearer(tokens))).json()["id"]
        now = datetime.now(UTC)
        body = _event(
            user, "INITIAL_PURCHASE", now, now + timedelta(days=30), environment="SANDBOX"
        )
        assert (await _hook(client, body)).json()["status"] == "ignored"
        assert (await client.get("/v1/me", headers=_bearer(tokens))).json()["vip"] is False


async def test_delete_account_erases_personal_data(api: tuple[httpx.AsyncClient, Any]) -> None:
    client, engine = api
    tokens = await _register(client)
    user = (await client.get("/v1/me", headers=_bearer(tokens))).json()["id"]
    now = datetime.now(UTC)
    await _hook(client, _event(user, "INITIAL_PURCHASE", now, now + timedelta(days=30), id="e9"))
    assert (await client.delete("/v1/me", headers=_bearer(tokens))).status_code == 204
    # le jeton d'accès encore valide ne donne plus rien
    assert (await client.get("/v1/me", headers=_bearer(tokens))).status_code == 401
    async with AsyncSession(engine) as session:
        assert (await session.execute(select(func.count()).select_from(User))).scalar() == 0
        assert (await session.execute(select(func.count()).select_from(RefreshToken))).scalar() == 0
        event = await session.get(RevenueCatEvent, "e9")
        assert event is not None and event.app_user_id is None and event.payload == {}
        # trace sans donnée personnelle : empreinte de l'identifiant, origine « self »
        [trace] = (await session.execute(select(AccountDeletion))).scalars()
        assert trace.source == "self" and trace.user_ref == admin_security.user_ref(user)
        assert user not in trace.user_ref
    # rejouer le webhook après suppression : idempotent, ne recrée rien
    replay = _event(user, "INITIAL_PURCHASE", now, now + timedelta(days=30), id="e9")
    assert (await _hook(client, replay)).json()["status"] == "duplicate"
    login = await client.post(
        "/v1/auth/login", json={"email": "a@example.com", "password": "un-mot-de-passe"}
    )
    assert login.status_code == 401


# --------------------------------------------------------------------------- sans base


class _Key:
    def __init__(self, key: Any) -> None:
        self.key = key


def _signed(private: Any, **claims: Any) -> str:
    now = int(datetime.now(UTC).timestamp())
    base = {"iss": "https://appleid.apple.com", "aud": "com.statpulse.app", "sub": "s-1"}
    return jwt.encode({"iat": now, "exp": now + 600, **base, **claims}, private, algorithm="RS256")


async def test_jwks_verifier_checks_signature_issuer_audience_and_expiry() -> None:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    verifier = auth.JwksVerifier(settings(apple_client_ids="com.statpulse.app"))

    class FakeJwks:
        def get_signing_key_from_jwt(self, token: str) -> _Key:
            return _Key(private.public_key())

    verifier.clients["apple"] = FakeJwks()  # type: ignore[assignment]
    identity = await verifier.verify("apple", _signed(private))
    assert identity == auth.Identity("apple", "s-1", audience="com.statpulse.app")
    now = int(datetime.now(UTC).timestamp())
    for bad in (
        _signed(other),  # mauvaise signature
        _signed(private, aud="com.autre.app"),
        _signed(private, iss="https://accounts.google.com"),
        _signed(private, iat=now - 7200, exp=now - 3600),
    ):
        with pytest.raises(auth.AuthError):
            await verifier.verify("apple", bad)
    with pytest.raises(HTTPException) as exc:  # Google non configuré
        await verifier.verify("google", _signed(private))
    assert exc.value.status_code == 503


async def test_login_routes_have_a_strict_rate_limit() -> None:
    app = create_app(settings=settings(auth_rate_limit_per_minute=2), store=MemoryStore())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client,
    ):
        body = {"email": "a@example.com", "password": "x"}
        codes = [(await client.post("/v1/auth/login", json=body)).status_code for _ in range(3)]
    assert codes == [503, 503, 429]


def test_access_token_is_short_and_typed() -> None:
    conf = settings()
    user = uuid.uuid4()
    token, ttl = auth.issue_access(user, conf)
    assert ttl == 15 * 60 and auth.decode_access(token, conf) == user
    forged = jwt.encode({"sub": str(user), "typ": "access"}, "autre-secret" * 4, algorithm="HS256")
    with pytest.raises(auth.AuthError):
        auth.decode_access(forged, conf)
    with pytest.raises(HTTPException):
        auth.issue_access(user, settings(jwt_secret="court"))


async def test_transfer_cancellation_and_deleted_accounts(
    api: tuple[httpx.AsyncClient, Any],
) -> None:
    client, engine = api
    a = await _register(client, "a@example.com")
    b = await _register(client, "b@example.com")
    ida = (await client.get("/v1/me", headers=_bearer(a))).json()["id"]
    idb = (await client.get("/v1/me", headers=_bearer(b))).json()["id"]
    now = datetime.now(UTC) - timedelta(minutes=10)
    await _hook(client, _event(ida, "INITIAL_PURCHASE", now, now + timedelta(days=30)))

    async def vip(tokens: dict[str, Any]) -> bool:
        return bool((await client.get("/v1/me", headers=_bearer(tokens))).json()["vip"])

    # restauration sur B : le droit quitte A
    transfer = _event(
        ida, "TRANSFER", now + timedelta(minutes=1), None,
        transferred_from=[ida], transferred_to=[idb],
    )  # fmt: skip
    assert (await _hook(client, transfer)).json()["status"] == "applied"
    assert not await vip(a) and await vip(b)
    # transfert vers un identifiant anonyme : B perd le droit (pas deux comptes VIP)
    anon = _event(
        idb, "TRANSFER", now + timedelta(minutes=2), None,
        transferred_from=[idb], transferred_to=["$RCAnonymousID:x"],
    )  # fmt: skip
    assert (await _hook(client, anon)).json()["status"] == "applied"
    assert not await vip(b)
    # résiliation ou impayé sans date d'expiration : jamais un droit à vie
    await _hook(
        client, _event(ida, "RENEWAL", now + timedelta(minutes=3), now + timedelta(days=30))
    )
    assert await vip(a)
    cancel = _event(ida, "CANCELLATION", now + timedelta(minutes=4), None)
    assert (await _hook(client, cancel)).json()["status"] == "applied"
    assert not await vip(a)
    # abonnement sans expiration : refusé (seul un achat non renouvelable peut être à vie)
    odd = _event(ida, "RENEWAL", now + timedelta(minutes=5), None)
    assert (await _hook(client, odd)).json()["status"] == "ignored"
    assert not await vip(a)
    # compte supprimé : les événements suivants ne gardent aucune donnée personnelle
    assert (await client.delete("/v1/me", headers=_bearer(b))).status_code == 204
    late = _event(idb, "RENEWAL", now + timedelta(minutes=6), now + timedelta(days=30), id="late")
    late["event"]["subscriber_attributes"] = {"$email": {"value": "b@example.com"}}
    assert (await _hook(client, late)).json()["status"] == "ignored"
    async with AsyncSession(engine) as session:
        row = await session.get(RevenueCatEvent, "late")
    assert row is not None and row.payload == {} and row.app_user_id is None
    # valeur hors format : 400 (pas un 500 que RevenueCat rejouerait sans fin)
    too_long = _event(ida, "RENEWAL", now, now + timedelta(days=1), id="x" * 300)
    assert (await _hook(client, too_long)).status_code == 400


async def test_public_reading_works_without_jwt_secret(migrated: Any) -> None:
    engine, _ = migrated
    app = create_app(
        engine=engine, mode="normal", settings=settings(jwt_secret=None), store=MemoryStore()
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client,
    ):
        r = await client.get("/v1/competitions", headers={"Authorization": "Bearer quelconque"})
        assert r.status_code == 200
        assert r.headers["vary"] == "Authorization"
        assert (
            await client.get("/v1/me", headers={"Authorization": "Bearer x"})
        ).status_code == 401
