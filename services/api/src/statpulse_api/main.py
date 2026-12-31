"""Application FastAPI."""

import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from statpulse_api import __version__
from statpulse_api.account_email import router as account_email_router
from statpulse_api.accounts import router as accounts_router
from statpulse_api.admin_routes import router as admin_router
from statpulse_api.apple import AppleConfigError, AppleTokenClient, AppleTokens
from statpulse_api.auth import IdTokenVerifier
from statpulse_api.feedback import router as feedback_router
from statpulse_api.me import router as me_router
from statpulse_api.media import router as media_router
from statpulse_api.routes import router
from statpulse_api.runtime import RedisStore, Runtime, Store, make_store
from statpulse_core import server_role
from statpulse_core.clock import Mode, set_clock
from statpulse_core.db import check_database, create_engine
from statpulse_core.settings import Settings, get_settings
from statpulse_providers.mailer import Mailer

log = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    version: str
    status: Literal["ok", "degraded"]
    database: Literal["ok", "error", "unconfigured"]
    mode: Mode


def create_app(
    *,
    engine: AsyncEngine | None = None,
    mode: Mode | None = None,
    store: Store | None = None,
    settings: Settings | None = None,
    verifier: IdTokenVerifier | None = None,
    mailer: Mailer | None = None,
    apple: AppleTokens | None = None,
) -> FastAPI:
    """Construit l'API. Les tests passent un moteur, un mode et un stockage ; sinon `.env`."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
        conf = settings or get_settings()
        chosen: Mode = mode or conf.statpulse_mode
        if chosen == "demo" and conf.statpulse_production:
            raise RuntimeError("mode démo désactivé sur ce serveur (STATPULSE_MODE=production)")
        if chosen != "demo" and conf.piloted_clock is not None:
            # répétition locale seulement (STATPULSE_REHEARSAL) : heure de l'application pilotée,
            # comptes et jetons à l'heure réelle (real_now n'est pas décalé dans l'API)
            set_clock(conf.piloted_clock)
            log.warning("horloge pilotée de répétition active : %s", conf.statpulse_rehearsal_clock)
        try:  # clé Sign in with Apple incomplète ou illisible : refus au démarrage, pas à la
            # première suppression de compte
            apple_tokens = apple or AppleTokenClient(conf)
        except AppleConfigError as exc:
            raise RuntimeError(str(exc)) from None
        own_engine = engine is None and bool(conf.database_url)
        db = create_engine(conf, mode=chosen) if own_engine else engine
        if own_engine and db is not None:
            # serveur (production ou démo) : la base doit porter le rôle de cette pile
            # (docs/adr/0020), sinon l'API ne démarre pas ; base injoignable au démarrage :
            # même refus, le conteneur redémarre jusqu'à ce qu'elle réponde
            try:
                await server_role.ensure(db, conf.server_role)
            except Exception as exc:
                await db.dispose()
                raise RuntimeError(f"rôle de la base non vérifié : {exc}") from exc
        st = store or await make_store(conf)
        app.state.runtime = Runtime(
            engine=db,
            mode=chosen,
            store=st,
            settings=conf,
            verifier=verifier,
            mailer=mailer,
            apple=apple_tokens,
        )
        yield
        if own_engine and db is not None:
            await db.dispose()
        if store is None and isinstance(st, RedisStore):
            await st.close()

    app = FastAPI(
        title="StatPulse API",
        version=__version__,
        description=(
            "Analyse statistique de matchs de football : probabilités, facteurs explicatifs et "
            "track record vérifiable. Toutes les dates sont en UTC."
        ),
        lifespan=lifespan,
    )

    @app.get(
        "/health",
        response_model=HealthResponse,
        tags=["system"],
        operation_id="getHealth",
        responses={503: {"model": HealthResponse, "description": "Base de données injoignable"}},
    )
    async def health(response: Response) -> HealthResponse:
        """Version en service (tag déployé, sinon celle du paquet), mode (normal ou démo) et
        état de la connexion à la base.

        503 quand la base est configurée mais injoignable : la surveillance externe et les
        contrôles de santé de Docker voient alors la panne (docs/adr/0015)."""
        rt: Runtime = app.state.runtime
        database: Literal["ok", "error", "unconfigured"]
        if rt.engine is None:
            database = "unconfigured"
        else:
            database = "ok" if await check_database(rt.engine) else "error"
        if database == "error":
            response.status_code = 503
        return HealthResponse(
            version=rt.settings.statpulse_version or __version__,
            status="ok" if database == "ok" else "degraded",
            database=database,
            mode=rt.mode,
        )

    # Le site (SITE_URL) appelle l'API depuis le navigateur pour les liens par e-mail
    # (suppression du compte, mot de passe) : seule son origine est autorisée, sans cookie.
    site = (settings or get_settings()).site_url.rstrip("/")
    if site:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[site],
            allow_methods=["GET", "POST"],
            allow_headers=["content-type"],
            allow_credentials=False,
        )

    app.include_router(router)
    app.include_router(media_router)
    app.include_router(accounts_router)
    app.include_router(account_email_router)
    app.include_router(me_router)
    app.include_router(feedback_router)
    app.include_router(admin_router)
    return app


app = create_app()
