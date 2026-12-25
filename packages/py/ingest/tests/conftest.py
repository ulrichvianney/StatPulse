import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from statpulse_core.models import Team


@pytest_asyncio.fixture
async def teams(migrated: tuple[AsyncEngine, str]) -> AsyncEngine:
    """Référentiel de test : trois équipes connues (Delta City reste inconnue)."""
    engine, _ = migrated
    async with async_sessionmaker(engine)() as s, s.begin():
        for name in ("Alpha FC", "Beta United", "Gamma Town"):
            s.add(Team(internal_key=f"TST:{name}", name=name, country="England"))
    return engine
