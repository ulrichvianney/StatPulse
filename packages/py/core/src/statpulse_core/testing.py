"""Aides de test partagées : migrations Alembic dans un schéma isolé."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

ROOT = Path(__file__).resolve().parents[5]


async def run_alembic(engine: AsyncEngine, schema: str, action: str, revision: str) -> None:
    """Exécute `alembic <action> <revision>` dans `schema`, sur une connexion injectée."""
    async with engine.connect() as conn:
        await conn.execute(text(f'SET search_path TO "{schema}"'))
        await conn.commit()
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "packages/py/core/alembic"))

        def apply(sync_conn: Connection) -> None:
            cfg.attributes["connection"] = sync_conn
            getattr(command, action)(cfg, revision)

        await conn.run_sync(apply)
        await conn.commit()
