"""Environnement Alembic (moteur asynchrone). L'URL vient de DATABASE_URL."""

import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from statpulse_core.db import create_engine, normalize_async_url
from statpulse_core.models import Base
from statpulse_core.settings import get_settings

config = context.config
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Mode `--sql` : génère le SQL sans se connecter."""
    url = get_settings().database_url or "postgresql+asyncpg://"
    context.configure(
        url=normalize_async_url(url),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_engine()
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
