"""Fixtures PostgreSQL communes : un schéma jetable par test.

Les tests de base de données s'exécutent si `TEST_DATABASE_URL` est défini (la CI le
fournit) ; sinon ils sont ignorés. Le schéma isolé évite tout droit `CREATE DATABASE`.
"""

import os
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from statpulse_core.db import normalize_async_url
from statpulse_core.testing import run_alembic


@pytest_asyncio.fixture
async def db_schema() -> AsyncIterator[tuple[AsyncEngine, str]]:
    """Schéma vide, détruit en fin de test. Ignoré sans TEST_DATABASE_URL."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL non défini")
    schema = f"test_{uuid.uuid4().hex[:12]}"
    engine = create_async_engine(
        normalize_async_url(url), connect_args={"server_settings": {"search_path": schema}}
    )
    async with engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    try:
        yield engine, schema
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}_demo" CASCADE'))
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await engine.dispose()


@pytest_asyncio.fixture
async def migrated(db_schema: tuple[AsyncEngine, str]) -> tuple[AsyncEngine, str]:
    """Schéma où toutes les migrations sont appliquées."""
    engine, schema = db_schema
    await run_alembic(engine, schema, "upgrade", "head")
    return engine, schema
