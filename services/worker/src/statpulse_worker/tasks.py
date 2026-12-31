"""Tâches Celery. Chaque tâche d'ingestion écrit dans `job_runs` (voir statpulse_ingest)."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Any

from celery.signals import worker_init, worker_ready
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core import demo, server_role
from statpulse_core.db import create_engine, create_session_factory
from statpulse_core.settings import Settings, get_settings
from statpulse_engine import demo_ops, service
from statpulse_ingest import ledger_publication, sync
from statpulse_ingest.jobs import track_job
from statpulse_providers import ApiSportsProvider, ProviderError, build_api_sports
from statpulse_providers.expo_push import ExpoPushClient
from statpulse_worker import scheduled, watchdog
from statpulse_worker.app import REDIS_URL, app

log = logging.getLogger("statpulse.worker")


async def read_plan(provider: ApiSportsProvider) -> None:
    """Plan réel lu sur le compte (`/status`, qui ne consomme rien), comme la CLI.

    Le fournisseur injoignable ou la clé refusée ne bloquent pas la tâche : le plan configuré
    (`API_SPORTS_PLAN`) est gardé, et l'appel suivant dira ce qu'il en est.
    """
    try:
        await provider.refresh_status()
    except ProviderError as exc:
        log.warning(
            "api_sports : /status illisible (%s), plan configuré %s gardé",
            type(exc).__name__,
            provider.plan.value,
        )


# Fournisseur « rapide » : une requête de 10 s au plus, sans nouvel essai.
QUICK_TIMEOUT = 10.0


@asynccontextmanager
async def runtime(
    *, quick: bool = False
) -> AsyncIterator[tuple[async_sessionmaker[AsyncSession], ApiSportsProvider]]:
    """Sessions et fournisseur construits depuis la configuration (clé côté serveur seulement).

    L'ingestion travaille toujours en mode normal et à l'heure réelle, même si le worker est
    configuré en démo : les matchs, absences et quotas sont des faits du monde réel. Le plan
    est lu sur le compte avant chaque tâche (`API_SPORTS_PLAN` si la lecture échoue).

    `quick` : pour les tâches dont le travail en base ne doit jamais attendre le fournisseur
    (recalcul H-45, règlement, rattrapage). Requêtes courtes sans nouvel essai, et plan non lu
    ici : le recalcul le lit lui-même, dans un temps borné ; le règlement n'en a pas besoin
    (`API_SPORTS_PLAN` reste la valeur du fournisseur).
    """
    engine = create_engine(mode="normal")
    sessions = create_session_factory(engine)
    settings = get_settings()
    provider = (
        build_api_sports(settings, sessions, timeout=QUICK_TIMEOUT, retry_waits=())
        if quick
        else build_api_sports(settings, sessions)
    )
    try:
        if not quick:
            await read_plan(provider)
        yield sessions, provider
    finally:
        await provider.aclose()
        await engine.dispose()


def run[T](
    job: Callable[[async_sessionmaker[AsyncSession], ApiSportsProvider], Awaitable[T]],
    *,
    quick: bool = False,
) -> T:
    async def main() -> T:
        demo.install_production_clock()  # jamais l'horloge démo d'une tâche précédente
        async with runtime(quick=quick) as (sessions, provider):
            return await job(sessions, provider)

    return asyncio.run(main())


@app.task(name="statpulse.ping")
def ping() -> str:
    return "pong"


@app.task(name="statpulse.sync_reference")
def sync_reference(competition: int, season: int) -> dict[str, Any]:
    return run(lambda s, p: sync.sync_reference(s, p, competition, season))


@app.task(name="statpulse.sync_fixtures")
def sync_fixtures(competition: int, season: int) -> dict[str, Any]:
    return run(lambda s, p: sync.sync_fixtures(s, p, competition, season))


@app.task(name="statpulse.sync_fixtures_by_date")
def sync_fixtures_by_date(day: str) -> dict[str, Any]:
    """`day` au format AAAA-MM-JJ (jour UTC)."""
    return run(lambda s, p: sync.sync_fixtures_by_date(s, p, date.fromisoformat(day)))


@app.task(name="statpulse.sync_injuries")
def sync_injuries(competition: int, season: int) -> dict[str, Any]:
    return run(lambda s, p: sync.sync_injuries(s, p, competition, season))


@app.task(name="statpulse.sync_player_stats")
def sync_player_stats(competition: int, season: int) -> dict[str, Any]:
    return run(lambda s, p: sync.sync_player_stats(s, p, competition, season))


@app.task(name="statpulse.backfill")
def backfill(competitions: list[int], seasons: list[int]) -> dict[str, Any]:
    return run(lambda s, p: sync.backfill(s, p, competitions, seasons))


async def predict_upcoming_job(
    sessions: async_sessionmaker[AsyncSession], day: date, now: datetime | None = None
) -> dict[str, Any]:
    """Publie en `provisional` les pronostics J-1 du jour UTC `day` (aucun appel fournisseur)."""
    async with track_job(sessions, "predict_upcoming", {"day": day.isoformat()}) as info:
        counts = await service.predict_day(sessions, day, now=now)
        info.update(counts)
        return counts


@app.task(name="statpulse.predict_upcoming")
def predict_upcoming(day: str) -> dict[str, Any]:
    """`day` au format AAAA-MM-JJ : jour UTC des matchs à pronostiquer. Beat désactivé."""

    async def main() -> dict[str, Any]:
        engine = create_engine()
        sessions = create_session_factory(engine)
        try:
            async with sessions() as session:  # horloge du mode configuré (démo : simulée)
                await demo.load_clock(session)
            return await predict_upcoming_job(sessions, date.fromisoformat(day), None)
        finally:
            demo.install_production_clock()
            await engine.dispose()

    return asyncio.run(main())


async def demo_tick_job(sessions: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
    """Mode démo : exécute les échéances dues jusqu'à l'heure simulée (vitesse > 0)."""
    async with track_job(sessions, "demo_tick", {}) as info:
        done = await demo_ops.tick(sessions)
        info.update(done)
        return done


@app.task(name="statpulse.demo_tick", soft_time_limit=50, time_limit=58)
def demo_tick() -> dict[str, Any]:
    """Toujours sur la chaîne démo (schéma `demo`), jamais sur la production."""

    async def main() -> dict[str, Any]:
        engine = create_engine(mode="demo")
        try:
            return await demo_tick_job(create_session_factory(engine))
        finally:
            await engine.dispose()

    return asyncio.run(main())


# --------------------------------------------------------------------------- tâches planifiées


def run_scheduled[T](
    job: Callable[[async_sessionmaker[AsyncSession]], Awaitable[T]],
) -> T:
    """Tâche planifiée du moteur : chaîne de production, horloge réelle."""

    async def main() -> T:
        demo.install_production_clock()  # jamais l'horloge démo d'une tâche précédente
        engine = create_engine(mode="normal")
        try:
            return await job(create_session_factory(engine))
        finally:
            await engine.dispose()

    return asyncio.run(main())


@app.task(name="statpulse.night_sync", soft_time_limit=1800, time_limit=1860)
def night_sync() -> dict[str, Any]:
    """30 min : début juillet, la relecture des stats joueurs de la saison écoulée coûte
    quelques centaines de requêtes (plan Pro) ; le reste de l'année, quelques minutes."""
    return run(lambda s, p: scheduled.night_sync(s, p))


@app.task(name="statpulse.day_before", soft_time_limit=1200, time_limit=1260)
def day_before() -> dict[str, Any]:
    return run_scheduled(scheduled.day_before)


def has_api_key(settings: Any) -> bool:
    key = settings.api_sports_key
    return key is not None and bool(key.get_secret_value().strip())


@app.task(name="statpulse.near_kickoff", soft_time_limit=240, time_limit=280)
def near_kickoff() -> dict[str, Any]:
    """Compositions officielles (plan Pro) puis recalcul H-45 : chaîne de production.

    Sans clé API, le recalcul se fait quand même, sans compositions. Le fournisseur est
    « rapide » et les compositions (plan compris) ont un temps borné : une panne d'API-Sports
    ne retarde jamais le recalcul au-delà du temps de la tâche.
    """
    if not has_api_key(get_settings()):
        return run_scheduled(scheduled.near_kickoff)
    demo.install_production_clock()  # jamais l'horloge démo d'une tâche précédente
    return run(lambda s, p: scheduled.near_kickoff(s, p, refresh_plan=True), quick=True)


@app.task(name="statpulse.odds_snapshots", soft_time_limit=600, time_limit=660)
def odds_snapshots() -> dict[str, Any]:
    """Cotes 1N2 la veille et avant le coup d'envoi (plan Pro) : CLV interne, jamais affichées."""
    return run(lambda s, p: scheduled.odds_snapshots(s, p))


@app.task(name="statpulse.settle", soft_time_limit=600, time_limit=660)
def settle() -> dict[str, Any]:
    """Règlement ; la resynchronisation des jours dus a un temps borné (fournisseur rapide).

    Sans clé API, le règlement se fait quand même, sur les résultats déjà en base.
    """
    if not has_api_key(get_settings()):
        return run_scheduled(lambda s: scheduled.settle(s, None))
    return run(lambda s, p: scheduled.settle(s, p), quick=True)


@app.task(name="statpulse.seal", soft_time_limit=120, time_limit=160)
def seal() -> dict[str, Any]:
    return run_scheduled(scheduled.seal)


@app.task(name="statpulse.purge_feedback", soft_time_limit=120, time_limit=160)
def purge_feedback() -> dict[str, Any]:
    """Avis de l'app : conservés FEEDBACK_RETENTION_MONTHS mois après réception (ADR 0017).
    Horloge réelle (comme `created_at`), même sur un serveur en mode démo."""
    months = get_settings().feedback_retention_months
    return run_scheduled(lambda s: scheduled.purge_feedback(s, months=months))


@app.task(name="statpulse.weekly_retrain", soft_time_limit=1800, time_limit=1860)
def weekly_retrain() -> dict[str, Any]:
    enabled = get_settings().statpulse_retrain_enabled
    return run_scheduled(lambda s: scheduled.weekly_retrain(s, enabled=enabled))


@app.task(name="statpulse.publish_hashes", soft_time_limit=600, time_limit=660)
def publish_hashes() -> dict[str, Any]:
    """Copie publique des jours scellés ; désactivée tant que dépôt et jeton manquent."""

    async def job(sessions: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
        try:
            publisher = ledger_publication.build_publisher(get_settings())
        except ledger_publication.PublicationDisabled:
            return await scheduled.publish_hashes(sessions, None)
        try:
            return await scheduled.publish_hashes(sessions, publisher)
        finally:
            await publisher.aclose()

    return run_scheduled(job)


@app.task(name="statpulse.send_notifications", soft_time_limit=240, time_limit=280)
def send_notifications() -> dict[str, Any]:
    """Notifications du mode configuré (démo : horloge simulée) ; NOTIFICATIONS_ENABLED requis."""
    settings = get_settings()

    async def main() -> dict[str, Any]:
        engine = create_engine()
        sessions = create_session_factory(engine)
        client = None
        if settings.notifications_enabled:
            token = settings.expo_access_token
            client = ExpoPushClient(token.get_secret_value() if token else None)
        try:
            try:
                async with sessions() as session:  # horloge du mode (démo : simulée)
                    await demo.load_clock(session)
            except demo.DemoNotStarted:
                return {"status": "demo_not_started"}
            return await scheduled.send_notifications(sessions, client)
        finally:
            if client is not None:
                await client.aclose()
            demo.install_production_clock()
            await engine.dispose()

    return asyncio.run(main())


@app.task(name="statpulse.watchdog", soft_time_limit=120, time_limit=150)
def watchdog_task() -> dict[str, Any]:
    """Surveillance d'exploitation (docs/adr/0015) : alertes et battement de cœur."""
    settings = get_settings()

    async def job(sessions: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
        state = watchdog.RedisAlertState(settings.redis_url or REDIS_URL)
        try:
            return await watchdog.run(sessions, settings, state)
        finally:
            await state.aclose()

    return run_scheduled(job)


@app.task(name="statpulse.catch_up", soft_time_limit=900, time_limit=960)
def catch_up() -> dict[str, Any]:
    """Rattrapage au démarrage : règlement et scellement dus (production, heure réelle).

    Comme le règlement : fournisseur rapide, et sans clé API, rattrapage sur ce qui est en base.
    """
    if not has_api_key(get_settings()):
        return run_scheduled(lambda s: scheduled.catch_up(s, None))
    demo.install_production_clock()
    return run(lambda s, p: scheduled.catch_up(s, p), quick=True)


def should_catch_up(settings: Any) -> bool:
    return bool(settings.statpulse_beat_enabled) and settings.statpulse_mode == "normal"


def check_server_role(settings: Settings | None = None) -> None:
    """Serveur (production ou démo) : la base doit porter le rôle de cette pile
    (docs/adr/0020). Sans effet ailleurs."""
    settings = settings or get_settings()
    role = settings.server_role
    if role is None:
        return

    async def main() -> None:
        engine = create_engine(settings)
        try:
            await server_role.ensure(engine, role)
        finally:
            await engine.dispose()

    asyncio.run(main())


@worker_init.connect
def _check_server_role_on_start(**_: Any) -> None:
    """Avant les processus et Beat : une pile démo branchée sur la base de production (ou
    l'inverse) ne lance aucune tâche. SystemExit traverse les signaux de Celery, qui ne
    rattrapent que les Exception."""
    try:
        check_server_role()
    except Exception as exc:
        log.critical("worker arrêté : rôle de la base non vérifié : %s", exc)
        raise SystemExit(1) from exc


@worker_ready.connect
def _catch_up_on_start(**_: Any) -> None:
    """Le worker (re)démarre : rattrape les tâches idempotentes manquées pendant l'arrêt.

    En démo, le tick rattrape déjà tout jusqu'à l'heure simulée.
    """
    if should_catch_up(get_settings()):
        catch_up.delay()
