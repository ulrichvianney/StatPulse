"""Back-office `/v1/admin` : 2FA obligatoire, rôles, CSRF, verrouillage, liste d'IP, audit.

Comptes créés comme le fait la CLI (`statpulse_core.admin_accounts`), secrets TOTP connus du
test ; données synthétiques uniquement.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from engine_db_support import aware, load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_api.main import create_app
from statpulse_api.runtime import MemoryStore
from statpulse_core import admin_accounts, admin_security
from statpulse_core.models import (
    AccountDeletion,
    AdminSession,
    AdminUser,
    AuditLog,
    AuthIdentity,
    FeatureFlag,
    LedgerEntry,
    Team,
    UnmatchedEntity,
    User,
)
from statpulse_core.settings import Settings
from statpulse_engine import service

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


KEY = "k" * 40
PASSWORD = "un mot de passe assez long"
AS_OF = datetime(2024, 11, 4, tzinfo=UTC)


def settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "database_url": None,
        "redis_url": None,
        "jwt_secret": "j" * 48,
        "admin_secret_key": KEY,
        "admin_cookie_secure": False,  # client de test en http
        "admin_login_rate_limit_per_minute": 1000,
        "auth_rate_limit_per_minute": 1000,
        **overrides,
    }
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


class Admins:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self.secrets: dict[str, str] = {}
        self.steps: dict[str, int] = {}

    async def create(self, email: str, role: str) -> None:
        enrollment = admin_accounts.new_enrollment(email)
        async with AsyncSession(self.engine) as session, session.begin():
            await admin_accounts.create(
                session, email=email, password=PASSWORD, role=role, enrollment=enrollment, key=KEY
            )
        self.secrets[email] = enrollment.secret

    def wrong(self, email: str) -> str:
        """Un code sûrement invalide (hors de la fenêtre acceptée)."""
        step = admin_security.current_step()
        valid = {admin_security.totp_at(self.secrets[email], step + d) for d in range(-1, 4)}
        return next(
            c
            for c in ("000000", "111111", "222222", "333333", "444444", "555555", "666666")
            if c not in valid
        )

    def code(self, email: str) -> str:
        """Un code neuf à chaque appel (pas courant, puis le suivant) : l'anti-rejeu refuse
        un pas déjà utilisé."""
        step = max(admin_security.current_step(), self.steps.get(email, 0) + 1)
        self.steps[email] = step
        return admin_security.totp_at(self.secrets[email], step)


@pytest_asyncio.fixture
async def admin_api(
    migrated: tuple[AsyncEngine, str],
) -> AsyncIterator[tuple[Any, AsyncEngine, Admins]]:
    engine, _ = migrated
    admins = Admins(engine)
    clients: list[Any] = []

    async def make(apple: Any = None, **overrides: Any) -> httpx.AsyncClient:
        app = create_app(
            engine=engine,
            mode="normal",
            settings=settings(**overrides),
            store=MemoryStore(),
            apple=apple,
        )
        ctx = app.router.lifespan_context(app)
        await ctx.__aenter__()
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        clients.append((ctx, client))
        return client

    yield make, engine, admins
    for ctx, client in reversed(clients):
        await client.aclose()
        await ctx.__aexit__(None, None, None)


async def _login(client: httpx.AsyncClient, admins: Admins, email: str) -> dict[str, str]:
    r = await client.post(
        "/v1/admin/auth/login",
        json={"email": email, "password": PASSWORD, "code": admins.code(email)},
    )
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": r.json()["csrf_token"]}


async def _audit(engine: AsyncEngine, action: str) -> list[AuditLog]:
    async with AsyncSession(engine) as session:
        rows = await session.execute(
            select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)
        )
        return list(rows.scalars())


async def test_login_requires_password_and_totp(admin_api: Any) -> None:
    make, engine, admins = admin_api
    await admins.create("ops@example.org", "admin")
    client = await make()

    # pas de session : rien n'est lisible, rien n'est modifiable
    assert (await client.get("/v1/admin/me")).status_code == 401
    flag = {"key": "value_bets_enabled", "enabled": False, "reason": "essai sans session"}
    assert (await client.put("/v1/admin/flags", json=flag)).status_code == 401

    # bon mot de passe, sans code ou avec un mauvais code : refus, aucun cookie
    no_code = {"email": "ops@example.org", "password": PASSWORD}
    assert (await client.post("/v1/admin/auth/login", json=no_code)).status_code == 422
    bad = await client.post(
        "/v1/admin/auth/login", json={**no_code, "code": admins.wrong("ops@example.org")}
    )
    assert bad.status_code == 401 and "sp_admin" not in bad.headers.get("set-cookie", "")
    wrong_pw = {
        "email": "ops@example.org",
        "password": "faux mot de passe",
        "code": admins.code("ops@example.org"),
    }
    assert (await client.post("/v1/admin/auth/login", json=wrong_pw)).status_code == 401
    unknown = {"email": "nobody@example.org", "password": PASSWORD, "code": "123456"}
    r = await client.post("/v1/admin/auth/login", json=unknown)
    assert r.status_code == 401 and r.json()["detail"] == bad.json()["detail"]  # même message
    assert len(await _audit(engine, "login_failed")) == 3

    code = admins.code("ops@example.org")
    ok = await client.post("/v1/admin/auth/login", json={**no_code, "code": code})
    assert ok.status_code == 200
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    me = (await client.get("/v1/admin/me")).json()
    assert me["role"] == "admin" and me["csrf_token"] == ok.json()["csrf_token"]
    assert (await client.get("/v1/admin/health")).headers["cache-control"] == "no-store"
    assert len(await _audit(engine, "login")) == 1

    # le même code ne sert qu'une fois (rejeu)
    other = await make()
    assert (
        await other.post("/v1/admin/auth/login", json={**no_code, "code": code})
    ).status_code == 401

    # déconnexion : CSRF exigé, puis session révoquée
    assert (await client.post("/v1/admin/auth/logout")).status_code == 403
    csrf = {"X-CSRF-Token": me["csrf_token"]}
    assert (await client.post("/v1/admin/auth/logout", headers=csrf)).status_code == 204
    assert (await client.get("/v1/admin/me")).status_code == 401


async def test_account_is_locked_after_repeated_failures(admin_api: Any) -> None:
    make, engine, admins = admin_api
    await admins.create("lock@example.org", "viewer")
    client = await make(admin_max_failed_logins=3)
    # un inconnu qui ne connaît que l'e-mail ne verrouille pas le compte
    for _ in range(4):
        body = {"email": "lock@example.org", "password": "mauvais", "code": "000000"}
        assert (await client.post("/v1/admin/auth/login", json=body)).status_code == 401
    async with AsyncSession(engine) as session:
        admin = await admin_accounts.find(session, "lock@example.org")
        assert admin.locked_until is None and admin.failed_logins == 0
    # mot de passe correct, second facteur faux à répétition : verrouillé
    for _ in range(3):
        body = {
            "email": "lock@example.org",
            "password": PASSWORD,
            "code": admins.wrong("lock@example.org"),
        }
        assert (await client.post("/v1/admin/auth/login", json=body)).status_code == 401
    good = {
        "email": "lock@example.org",
        "password": PASSWORD,
        "code": admins.code("lock@example.org"),
    }
    assert (await client.post("/v1/admin/auth/login", json=good)).status_code == 401  # verrouillé
    async with AsyncSession(engine) as session, session.begin():
        await admin_accounts.unlock(session, "lock@example.org")
    good["code"] = admins.code("lock@example.org")
    assert (await client.post("/v1/admin/auth/login", json=good)).status_code == 200


async def test_same_code_in_parallel_opens_a_single_session(admin_api: Any) -> None:
    """Anti-rejeu sous concurrence (code relayé par un proxy d'hameçonnage) : ligne verrouillée."""
    make, engine, admins = admin_api
    await admins.create("race@example.org", "viewer")
    a, b = await make(), await make()
    body = {
        "email": "race@example.org",
        "password": PASSWORD,
        "code": admins.code("race@example.org"),
    }
    results = await asyncio.gather(
        a.post("/v1/admin/auth/login", json=body), b.post("/v1/admin/auth/login", json=body)
    )
    assert sorted(r.status_code for r in results) == [200, 401]
    async with AsyncSession(engine) as session:
        assert await session.scalar(select(func.count()).select_from(AdminSession)) == 1


async def test_enrollment_code_cannot_open_a_session() -> None:
    """Le code tapé dans la CLI à l'enrôlement est déjà consommé."""
    enrollment = admin_accounts.new_enrollment("cli@example.org")
    code = admin_security.totp_at(enrollment.secret, admin_security.current_step())
    step = admin_accounts.confirm_code(enrollment, code)
    assert admin_security.match_totp(enrollment.secret, code, step) is None


async def test_unknown_account_and_unavailable_limiter(admin_api: Any) -> None:
    make, engine, _ = admin_api
    client = await make()
    typed = {"email": "pas-un-compte@example.org", "password": PASSWORD, "code": "123456"}
    assert (await client.post("/v1/admin/auth/login", json=typed)).status_code == 401
    [row] = await _audit(engine, "login_failed")
    assert row.admin_email is None and "pas-un-compte" not in (row.target_id or "")

    class Down(MemoryStore):
        async def incr(self, key: str, ttl: int) -> int:
            raise ConnectionError("redis indisponible")

    app = create_app(engine=engine, mode="normal", settings=settings(), store=Down())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as down,
    ):
        r = await down.post("/v1/admin/auth/login", json=typed)
        assert r.status_code == 503  # jamais de connexion sans limitation des tentatives


async def test_roles_csrf_and_short_sessions(admin_api: Any) -> None:
    make, engine, admins = admin_api
    await admins.create("viewer@example.org", "viewer")
    await admins.create("operator@example.org", "operator")
    viewer = await make()
    csrf = await _login(viewer, admins, "viewer@example.org")

    # un viewer lit tout, ne modifie rien
    for path in (
        "/v1/admin/health",
        "/v1/admin/flags",
        "/v1/admin/models",
        "/v1/admin/audit",
        "/v1/admin/users",
    ):
        assert (await viewer.get(path)).status_code == 200, path
    flag = {"key": "official_lineups_available", "enabled": True, "reason": "essai par un viewer"}
    assert (await viewer.put("/v1/admin/flags", json=flag, headers=csrf)).status_code == 403
    assert (
        await viewer.post("/v1/admin/ledger/1/cancel", json={"reason": "x" * 12}, headers=csrf)
    ).status_code == 403

    # un opérateur sans jeton CSRF est refusé ; il ne touche pas aux drapeaux
    operator = await make()
    op_csrf = await _login(operator, admins, "operator@example.org")
    adopt = await operator.post("/v1/admin/data/unmatched/1/adopt", json={})
    assert adopt.status_code == 403 and "CSRF" in adopt.json()["detail"]
    bad_csrf = {"X-CSRF-Token": "pas-le-bon"}
    assert (
        await operator.post("/v1/admin/data/unmatched/1/adopt", json={}, headers=bad_csrf)
    ).status_code == 403
    assert (await operator.put("/v1/admin/flags", json=flag, headers=op_csrf)).status_code == 403

    # inactivité au-delà de la limite : session expirée
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(AdminSession).values(last_seen_at=datetime.now(UTC) - timedelta(hours=1))
        )
    assert (await viewer.get("/v1/admin/me")).status_code == 401


async def test_ip_allowlist_and_missing_key(admin_api: Any) -> None:
    make, _, admins = admin_api
    for name in (
        "a",
        "b",
        "c",
        "d",
        "e",
    ):  # un compte par connexion : chaque code ne sert qu'une fois
        await admins.create(f"ip-{name}@example.org", "viewer")

    def body(name: str) -> dict[str, str]:
        email = f"ip-{name}@example.org"
        return {"email": email, "password": PASSWORD, "code": admins.code(email)}

    blocked = await make(admin_ip_allowlist="10.0.0.0/8")
    assert (await blocked.post("/v1/admin/auth/login", json=body("a"))).status_code == 403
    local = await make(admin_ip_allowlist="10.0.0.0/8, 127.0.0.1")  # IP du client ASGI de test
    assert (await local.post("/v1/admin/auth/login", json=body("a"))).status_code == 200
    # derrière le proxy de confiance : l'adresse ajoutée par le proxy fait foi
    proxied = await make(admin_ip_allowlist="10.0.0.0/8", api_trust_proxy=True)
    forwarded = {"X-Forwarded-For": "203.0.113.9, 10.1.2.3"}
    r = await proxied.post("/v1/admin/auth/login", json=body("b"), headers=forwarded)
    assert r.status_code == 200
    spoofed = {"X-Forwarded-For": "10.1.2.3, 203.0.113.9"}
    r = await proxied.post("/v1/admin/auth/login", json=body("c"), headers=spoofed)
    assert r.status_code == 403

    # relais du site : seule une adresse signée avec ADMIN_RELAY_SECRET est crue
    relay_secret = "r" * 40
    relayed = await make(admin_ip_allowlist="10.0.0.0/8", admin_relay_secret=relay_secret)
    signed = {
        "X-Admin-Client-IP": "10.4.5.6",
        "X-Admin-Relay-Signature": admin_security.relay_signature(relay_secret, "10.4.5.6"),
    }
    assert (
        await relayed.post("/v1/admin/auth/login", json=body("d"), headers=signed)
    ).status_code == 200
    forged = {
        "X-Admin-Client-IP": "10.4.5.6",
        "X-Admin-Relay-Signature": admin_security.relay_signature("x" * 40, "10.4.5.6"),
    }
    assert (
        await relayed.post("/v1/admin/auth/login", json=body("e"), headers=forged)
    ).status_code == 403
    unsigned = {"X-Admin-Client-IP": "10.4.5.6"}
    assert (
        await relayed.post("/v1/admin/auth/login", json=body("e"), headers=unsigned)
    ).status_code == 403

    # sans clé : 503, mais une adresse hors liste reçoit 403 sans rien apprendre de plus
    unconfigured = await make(admin_secret_key=None)
    assert (await unconfigured.get("/v1/admin/me")).status_code == 503
    hidden = await make(admin_secret_key=None, admin_ip_allowlist="10.0.0.0/8")
    assert (await hidden.get("/v1/admin/me")).status_code == 403


async def test_operator_adopts_an_unmatched_team_with_audit(admin_api: Any) -> None:
    make, engine, admins = admin_api
    await admins.create("data@example.org", "operator")
    async with AsyncSession(engine) as session, session.begin():
        entity = UnmatchedEntity(
            provider="api_sports",
            entity_type="team",
            key="9001",
            external_id="9001",
            name="Synthetic Rovers",
            context={"competition": 39},
            occurrences=3,
        )
        session.add(entity)
        await session.flush()
        entity_id = entity.id
    client = await make()
    csrf = await _login(client, admins, "data@example.org")
    listed = (await client.get("/v1/admin/data/unmatched")).json()
    assert [e["id"] for e in listed] == [entity_id]
    r = await client.post(f"/v1/admin/data/unmatched/{entity_id}/adopt", json={}, headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json()["internal_key"] == "ENG:Synthetic Rovers"
    assert (await client.get("/v1/admin/data/unmatched")).json() == []
    again = await client.post(f"/v1/admin/data/unmatched/{entity_id}/adopt", json={}, headers=csrf)
    assert again.status_code == 409
    [row] = await _audit(engine, "unmatched_adopt")
    assert row.admin_email == "data@example.org" and row.role == "operator"
    assert row.before and row.before["name"] == "Synthetic Rovers"
    assert row.after and row.after["internal_key"] == "ENG:Synthetic Rovers"
    async with AsyncSession(engine) as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(Team)
                .where(Team.internal_key == "ENG:Synthetic Rovers")
            )
            == 1
        )


async def test_operator_cancels_a_ledger_line_with_a_reason(
    admin_api: Any, synth: Synthetic
) -> None:
    make, engine, admins = admin_api
    await admins.create("journal@example.org", "operator")
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref, before=AS_OF)
        week = [
            int(r["match_id"])
            for r in synth.rows
            if AS_OF <= aware(r["kickoff"]) < AS_OF + timedelta(days=7)
            and r["competition"] == "SYN1"
        ][:1]
        await load_fixtures(session, synth, ref, match_ids=set(week), unplayed=True)
        computed = await service.compute(session, ref.fixture_ids[week[0]], AS_OF)
        published = await service.publish(session, computed, now=AS_OF)
    seq = published.ledger_seq
    client = await make()
    csrf = await _login(client, admins, "journal@example.org")

    found = (
        await client.get("/v1/admin/ledger/entries", params={"fixture_id": computed.fixture_id})
    ).json()
    assert [e["seq"] for e in found] == [seq] and found[0]["corrected_by"] is None
    short = await client.post(
        f"/v1/admin/ledger/{seq}/cancel", json={"reason": "court"}, headers=csrf
    )
    assert short.status_code == 422  # motif obligatoire, 10 caractères minimum
    r = await client.post(
        f"/v1/admin/ledger/{seq}/cancel", json={"reason": "Match reporté (essai)"}, headers=csrf
    )
    assert r.status_code == 200, r.text
    cancel_seq = r.json()["seq"]
    assert r.json()["entry_type"] == "cancel" and cancel_seq == seq + 1
    again = await client.post(
        f"/v1/admin/ledger/{seq}/cancel", json={"reason": "Deuxième annulation"}, headers=csrf
    )
    assert again.status_code == 409  # garde-fou du moteur : déjà annulée
    rows = (
        await client.get("/v1/admin/ledger/entries", params={"fixture_id": computed.fixture_id})
    ).json()
    assert {e["seq"] for e in rows} == {seq, cancel_seq}
    assert next(e for e in rows if e["seq"] == seq)["corrected_by"] == cancel_seq
    [row] = await _audit(engine, "ledger_cancel")
    assert row.reason == "Match reporté (essai)" and row.target_id == str(seq)
    async with AsyncSession(engine) as session:
        assert await session.scalar(select(func.count()).select_from(LedgerEntry)) == 2


async def test_flags_by_country_follow_launch_countries(admin_api: Any) -> None:
    """Liste d'exemple `CI,SN,CM` (#97) : un drapeau par pays ne vise que « * » ou ces pays."""
    make, _, admins = admin_api
    await admins.create("pays@example.org", "admin")
    client = await make(launch_countries="CI,SN,CM")
    csrf = await _login(client, admins, "pays@example.org")
    assert (await client.get("/v1/admin/launch-countries")).json() == ["CI", "SN", "CM"]
    flag = {"key": "official_lineups_available", "enabled": True, "reason": "Essai par pays"}
    r = await client.put("/v1/admin/flags", json={**flag, "country": "FR"}, headers=csrf)
    assert r.status_code == 422 and "LAUNCH_COUNTRIES" in r.json()["detail"]
    for country in ("SN", "*"):
        r = await client.put("/v1/admin/flags", json={**flag, "country": country}, headers=csrf)
        assert r.status_code == 200, r.text


async def test_flags_need_admin_and_value_bets_needs_confirmation(admin_api: Any) -> None:
    make, engine, admins = admin_api
    await admins.create("boss@example.org", "admin")
    client = await make()
    csrf = await _login(client, admins, "boss@example.org")
    base = {"key": "value_bets_enabled", "enabled": True, "reason": "Essai de confirmation"}
    r = await client.put("/v1/admin/flags", json=base, headers=csrf)
    assert r.status_code == 422 and "confirm" in r.json()["detail"]
    async with AsyncSession(engine) as session:
        assert not (await session.get(FeatureFlag, ("value_bets_enabled", "*", "*"))).enabled  # type: ignore[union-attr]
    unknown = {**base, "key": "unknown_flag", "enabled": False}
    assert (await client.put("/v1/admin/flags", json=unknown, headers=csrf)).status_code == 404
    lineups = {
        "key": "official_lineups_available",
        "country": "FR",
        "platform": "ios",
        "enabled": True,
        "reason": "Compositions disponibles en France",
    }
    r = await client.put("/v1/admin/flags", json=lineups, headers=csrf)
    assert r.status_code == 200 and r.json()["enabled"] is True
    confirmed = {**base, "confirm": "value_bets_enabled"}
    assert (await client.put("/v1/admin/flags", json=confirmed, headers=csrf)).status_code == 200
    rows = await _audit(engine, "flag_set")
    assert [r.target_id for r in rows] == [
        "official_lineups_available|FR|ios",
        "value_bets_enabled|*|*",
    ]
    assert rows[0].before is None and rows[0].after and rows[0].after["enabled"] is True
    assert (
        rows[1].before
        and rows[1].before["enabled"] is False
        and rows[1].reason == "Essai de confirmation"
    )


async def test_users_search_and_deletion_on_request(admin_api: Any) -> None:
    make, engine, admins = admin_api
    await admins.create("support@example.org", "admin")
    async with AsyncSession(engine) as session, session.begin():
        user = User(
            email="client_1@example.org", locale="fr", country="FR", adult_confirmed_at=AS_OF
        )
        other = User(email="autre@example.org", locale="en", country="GB", adult_confirmed_at=AS_OF)
        session.add_all([user, other])
        await session.flush()
        user_id = user.id
        session.add(
            AuthIdentity(
                user_id=user_id,
                provider="apple",
                subject="s-admin",
                apple_refresh_token="r-admin",
                apple_client_id=APP,
            )
        )
    apple = Revoker()
    client = await make(apple=apple)
    csrf = await _login(client, admins, "support@example.org")
    found = (await client.get("/v1/admin/users", params={"q": "client_"})).json()
    assert [u["id"] for u in found] == [str(user_id)]
    assert found[0]["vip"] is False and "password_hash" not in found[0]
    assert (await client.get("/v1/admin/users", params={"q": "%"})).json() == []  # joker échappé

    wrong = {"reason": "Demande par e-mail au support", "confirm_id": str(uuid.uuid4())}
    r = await client.request("DELETE", f"/v1/admin/users/{user_id}", json=wrong, headers=csrf)
    assert r.status_code == 422
    good = {**wrong, "confirm_id": str(user_id)}
    r = await client.request("DELETE", f"/v1/admin/users/{user_id}", json=good, headers=csrf)
    assert r.status_code == 204
    deletions = (await client.get("/v1/admin/users/deletions")).json()
    assert [d["source"] for d in deletions] == ["admin"]
    assert apple.revoked == [(APP, "r-admin")]  # autorisation Sign in with Apple révoquée
    [row] = await _audit(engine, "user_delete")
    assert row.reason == "Demande par e-mail au support"
    assert "client_1" not in str(row.before)  # pas d'e-mail dans l'audit
    # même empreinte que la trace de suppression, jamais l'identifiant en clair
    assert row.target_id == admin_security.user_ref(user_id) and str(user_id) not in str(row)
    async with AsyncSession(engine) as session:
        assert await session.get(User, user_id) is None
        assert await session.scalar(select(func.count()).select_from(AccountDeletion)) == 1


async def test_audit_log_is_append_only(admin_api: Any) -> None:
    _, engine, admins = admin_api
    await admins.create("audit@example.org", "admin")  # écrit une ligne `admin_create`
    for statement in (
        "UPDATE audit_log SET reason = 'x'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
    ):
        async with AsyncSession(engine) as session:
            with pytest.raises(DBAPIError, match="ajout seul"):
                await session.execute(text(statement))
    async with AsyncSession(engine) as session:
        admin = (await session.execute(select(AdminUser))).scalar_one()
        # le secret TOTP n'est jamais stocké en clair
        assert admins.secrets["audit@example.org"].encode() not in admin.totp_secret
