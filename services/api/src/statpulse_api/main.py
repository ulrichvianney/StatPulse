"""Application FastAPI."""

from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from statpulse_api import __version__
from statpulse_core.db import check_database, create_engine
from statpulse_core.settings import get_settings


class HealthResponse(BaseModel):
    version: str
    status: Literal["ok", "degraded"]
    database: Literal["ok", "error", "unconfigured"]


@asynccontextmanager
async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
    app.state.engine = create_engine() if get_settings().database_url else None
    yield
    if app.state.engine is not None:
        await app.state.engine.dispose()


app = FastAPI(title="StatPulse API", version=__version__, lifespan=lifespan)


@app.get("/health", response_model=HealthResponse, tags=["system"], operation_id="getHealth")
async def health() -> HealthResponse:
    """Version de l'API et état de la connexion à la base de données."""
    engine: AsyncEngine | None = getattr(app.state, "engine", None)
    database: Literal["ok", "error", "unconfigured"]
    if engine is None:
        database = "unconfigured"
    else:
        database = "ok" if await check_database(engine) else "error"
    return HealthResponse(
        version=__version__,
        status="ok" if database == "ok" else "degraded",
        database=database,
    )
