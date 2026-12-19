"""Connexion SQLAlchemy asynchrone."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from statpulse_core.settings import Settings, get_settings


def normalize_async_url(url: str) -> str:
    """Force le pilote asyncpg (`postgresql://` -> `postgresql+asyncpg://`)."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+asyncpg://" + url[len(prefix) :]
    return url


def create_engine(settings: Settings | None = None) -> AsyncEngine:
    settings = settings or get_settings()
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL n'est pas défini")
    return create_async_engine(normalize_async_url(settings.database_url), pool_pre_ping=True)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker:  # type: ignore[type-arg]
    return async_sessionmaker(engine, expire_on_commit=False)


async def check_database(engine: AsyncEngine) -> bool:
    """Vrai si la base répond à `SELECT 1`."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        return False
    return True
