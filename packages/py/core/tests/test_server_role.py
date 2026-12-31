"""Rôle de la base sur le serveur (docs/adr/0020) : écrit une fois, jamais changé, vérifié au
démarrage ; une base de démonstration ne devient jamais celle de la production."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core import server_role


def _sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def _claim(engine: AsyncEngine, role: server_role.Role) -> bool:
    async with _sessions(engine)() as session, session.begin():
        return await server_role.claim(session, role)


async def test_claim_once_then_refuse_the_other_role(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    with pytest.raises(server_role.RoleError, match="non marquée"):
        await server_role.ensure(engine, "production")
    await server_role.ensure(engine, None)  # hors serveur : aucune vérification
    assert await _claim(engine, "production") is True
    assert await _claim(engine, "production") is False  # redéploiement : rien ne change
    with pytest.raises(server_role.RoleError, match="celle de la production"):
        await _claim(engine, "demo")
    await server_role.ensure(engine, "production")
    with pytest.raises(server_role.RoleError, match="refuse de démarrer"):
        await server_role.ensure(engine, "demo")


async def test_role_never_changes(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    await _claim(engine, "demo")
    for sql in (
        "UPDATE server_role SET role = 'production'",
        "DELETE FROM server_role",
        "TRUNCATE server_role",
        "INSERT INTO server_role (id, role) VALUES (2, 'production')",
    ):
        with pytest.raises(DBAPIError):
            async with engine.begin() as conn:
                await conn.execute(text(sql))
    async with _sessions(engine)() as session:
        assert await server_role.current(session) == "demo"


async def test_production_refuses_an_unmarked_base_with_demo_data(
    migrated: tuple[AsyncEngine, str],
) -> None:
    """Base non marquée qui a servi à la démo (horloge démo démarrée) : refusée pour la
    production ; la démo, elle, peut la marquer (aucun journal de production)."""
    engine, _ = migrated
    now = datetime(2025, 1, 15, 8, tzinfo=UTC)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO demo_clock (id, sim_anchor, real_anchor, speed, processed_until)"
                " VALUES (1, :t, :t, 0, :t)"
            ),
            {"t": now},
        )
    async with _sessions(engine)() as session:
        seen = await server_role.contents(session)
    assert seen.role is None and seen.demo_total == 1 and seen.production_ledger == 0
    assert seen.users == 0
    assert any(name.endswith("_demo.prediction_ledger") for name in seen.demo_rows)
    with pytest.raises(server_role.RoleError, match="données de démonstration"):
        await _claim(engine, "production")
    assert await _claim(engine, "demo") is True


async def test_demo_session_reads_the_role_of_the_main_schema(
    migrated: tuple[AsyncEngine, str],
) -> None:
    """La pile démo se connecte avec `search_path = <démo>, <principal>` : elle lit le rôle du
    schéma principal, comme une session normale."""
    engine, schema = migrated
    await _claim(engine, "demo")
    async with engine.connect() as conn:
        await conn.execute(text(f'SET search_path TO "{schema}_demo", "{schema}"'))
        session = AsyncSession(bind=conn)
        try:
            assert await server_role.current(session) == "demo"
            await server_role.check(session, "demo")
            with pytest.raises(server_role.RoleError):
                await server_role.check(session, "production")
        finally:
            await session.close()


async def test_demo_refuses_an_unmarked_base_with_a_production_ledger(
    migrated: tuple[AsyncEngine, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Base non marquée qui contient un journal de production : jamais marquée pour la démo
    (le journal, rempli par le moteur, est simulé par le relevé de contenu)."""
    engine, _ = migrated

    async def with_ledger(session: AsyncSession) -> server_role.Contents:
        return server_role.Contents(None, {}, 3, 0)

    monkeypatch.setattr(server_role, "contents", with_ledger)
    with pytest.raises(server_role.RoleError, match="journal de production"):
        await _claim(engine, "demo")
    async with _sessions(engine)() as session:
        assert await server_role.current(session) is None
