"""Connexion SQLAlchemy asynchrone."""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from statpulse_core.clock import Mode
from statpulse_core.settings import Settings, get_settings


def normalize_async_url(url: str) -> str:
    """Force le pilote asyncpg (`postgresql://` -> `postgresql+asyncpg://`)."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+asyncpg://" + url[len(prefix) :]
    return url


DEMO_SCHEMA = "demo"


def connect_args(mode: Mode) -> dict[str, Any]:
    """Paramètres de session PostgreSQL d'un mode.

    En démo, `search_path = demo, public` : les tables du journal (pronostics, variables figées,
    règlements, hashes quotidiens, versions de modèle) sont lues et écrites dans le schéma
    `demo`, le référentiel (matchs, équipes) dans `public`. `statpulse.mode` est lu par les
    triggers qui refusent toute écriture croisée entre les deux chaînes.
    """
    settings: dict[str, str] = {"statpulse.mode": mode}
    if mode == "demo":
        settings["search_path"] = f"{DEMO_SCHEMA},public"
    return {"server_settings": settings}


def create_engine(settings: Settings | None = None, mode: Mode | None = None) -> AsyncEngine:
    settings = settings or get_settings()
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL n'est pas défini")
    return create_async_engine(
        normalize_async_url(settings.database_url),
        pool_pre_ping=True,
        connect_args=connect_args(mode or settings.statpulse_mode),
    )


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
