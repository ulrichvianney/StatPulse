"""Tâches planifiées du worker (Celery Beat, activable par `STATPULSE_BEAT_ENABLED`).

Chaque tâche :
- prend un verrou PostgreSQL propre à son nom (`pg_try_advisory_lock`) : une seule exécution
  à la fois, même avec plusieurs workers ; une exécution qui trouve le verrou pris s'arrête ;
- est tracée dans `job_runs` (`track_job`) ;
- est idempotente : deux exécutions = un seul effet (gardes du journal, règlement unique,
  scellement unique, cache fournisseur) ;
- respecte le quota du fournisseur : `QuotaExceeded` met la tâche en pause proprement
  (`job_runs.status = paused`) au lieu d'échouer.

Les heures : synchronisation de nuit 03:00 UTC, pronostics J-1 18:00 UTC, recalcul H-45 toutes
les 5 min, règlement toutes les 15 min (3 h après le coup d'envoi), scellement 00:05 UTC.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core import clock
from statpulse_core.models import Fixture, JobRun, Prediction
from statpulse_engine import ledger, schedule, settlement
from statpulse_ingest import ledger_publication, sync
from statpulse_ingest.jobs import track_job
from statpulse_providers import ApiSportsProvider, ProviderError, QuotaExceeded
from statpulse_providers.config import API_SPORTS_COMPETITIONS
from statpulse_providers.expo_push import ExpoPushClient
from statpulse_providers.github_ledger import GitHubLedgerPublisher, LedgerPublishConflict
from statpulse_worker import notifications

Sessions = async_sessionmaker[AsyncSession]
log = logging.getLogger("statpulse.worker")
NIGHT_MAX_AGE = timedelta(hours=20)  # absences relues chaque nuit (le cache sinon n'expire pas)
RESYNC_EVERY = timedelta(hours=3)
FROZEN_STATUSES = ("PST", "CANC", "ABD", "AWD", "WO", "SUSP", "INT")


def lock_key(name: str) -> int:
    """Clé d'advisory lock stable (64 bits signés) dérivée du nom de la tâche."""
    digest = hashlib.sha256(f"statpulse:task:{name}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


@asynccontextmanager
async def task_lock(sessions: Sessions, name: str) -> AsyncIterator[bool]:
    """Vrai si le verrou est obtenu ; tenu sur une connexion dédiée jusqu'à la fin du bloc.

    Connexion en autocommit (pas de transaction ouverte pendant la tâche) qui ne retourne pas
    au pool avant le déverrouillage : les verrous de session étant réentrants, une connexion
    rendue au pool laisserait une autre exécution le « reprendre ».
    """
    engine: AsyncEngine = sessions.kw["bind"]
    async with engine.connect() as raw:
        conn = await raw.execution_options(isolation_level="AUTOCOMMIT")
        key = lock_key(name)
        got = bool(
            (await conn.execute(text("SELECT pg_try_advisory_lock(:k)").bindparams(k=key))).scalar()
        )
        try:
            yield got
        finally:
            if got:
                await conn.execute(text("SELECT pg_advisory_unlock(:k)").bindparams(k=key))


async def locked(
    sessions: Sessions, name: str, body: Callable[[dict[str, Any]], Awaitable[None]]
) -> dict[str, Any]:
    """Exécute `body` sous verrou et dans `job_runs` ; quota atteint = pause, pas échec."""
    async with task_lock(sessions, name) as got:
        if not got:
            log.warning("tâche %s sautée : une exécution tient déjà le verrou", name)
            return {"skipped": "déjà en cours"}
        try:
            async with track_job(sessions, name) as info:
                await body(info)
                return dict(info)
        except QuotaExceeded as exc:
            return {"status": "paused", "error": str(exc)}


def api_sports_season(day: date) -> int:
    """Saison API-Sports (année de début) d'une date : août à juin, bascule au 1er juillet."""
    return day.year if day.month >= 7 else day.year - 1


async def _each(info: dict[str, Any], label: str, call: Callable[[], Awaitable[Any]]) -> None:
    """Un appel fournisseur ; une erreur (plan, réseau) est notée, le quota interrompt tout."""
    try:
        await call()
        info[label] = "ok"
    except QuotaExceeded:
        info["status"] = "paused"
        raise
    except ProviderError as exc:
        info.setdefault("errors", []).append(f"{label}: {exc}")


def _fail_if_nothing_worked(info: dict[str, Any], calls: int) -> None:
    """Tous les appels fournisseur en erreur (clé refusée, compte suspendu...) : la tâche est
    en échec, pour que la surveillance alerte. Des erreurs isolées restent notées sans échec."""
    errors = info.get("errors", [])
    if calls and len(errors) >= calls:
        info["status"] = "failed"
        info["error"] = f"{len(errors)} appel(s) fournisseur sur {calls} en erreur : {errors[0]}"


async def night_sync(
    sessions: Sessions, provider: ApiSportsProvider, *, now: datetime | None = None
) -> dict[str, Any]:
    """Résultats de la veille, calendrier du jour et du lendemain, absences de la saison."""
    today = (now or clock.real_now()).astimezone(UTC).date()

    async def body(info: dict[str, Any]) -> None:
        for offset in (-1, 0, 1):
            day = today + timedelta(days=offset)
            await _each(
                info,
                f"fixtures:{day.isoformat()}",
                lambda day=day: sync.sync_fixtures_by_date(sessions, provider, day),  # type: ignore[misc]
            )
        season = api_sports_season(today)
        for comp in API_SPORTS_COMPETITIONS:
            await _each(
                info,
                f"injuries:{comp.api_sports_id}/{season}",
                lambda c=comp.api_sports_id: sync.sync_injuries(  # type: ignore[misc]
                    sessions, provider, c, season, max_age=NIGHT_MAX_AGE
                ),
            )
        _fail_if_nothing_worked(info, calls=3 + len(API_SPORTS_COMPETITIONS))

    return await locked(sessions, "night_sync", body)


async def day_before(sessions: Sessions, *, now: datetime | None = None) -> dict[str, Any]:
    """18:00 UTC : pronostics `provisional` des matchs du lendemain (UTC)."""
    when = now or clock.now()

    async def body(info: dict[str, Any]) -> None:
        # ancré sur le créneau de 18:00 : exécutée en retard après minuit, elle vise toujours
        # les matchs du lendemain de ce créneau (et non J+2)
        slot_day = (when.astimezone(UTC) - timedelta(hours=18)).date()
        tomorrow = slot_day + timedelta(days=1)
        info.update(await schedule.publish_day_before(sessions, tomorrow, now=now))

    return await locked(sessions, "day_before", body)


async def near_kickoff(sessions: Sessions, *, now: datetime | None = None) -> dict[str, Any]:
    """Toutes les 5 min : recalcul des matchs qui commencent dans les 45 min.

    Une ligne `supersede` n'est écrite que si une probabilité 1N2 bouge d'au moins 0,5 point ;
    sinon rien. Les compositions officielles ne sont pas disponibles avec le plan gratuit.
    """

    async def body(info: dict[str, Any]) -> None:
        info.update(await schedule.recalc_near_kickoff(sessions, now=now))

    return await locked(sessions, "near_kickoff", body)


async def settle(
    sessions: Sessions, provider: ApiSportsProvider | None, *, now: datetime | None = None
) -> dict[str, Any]:
    """Toutes les 15 min : règlement des matchs commencés depuis au moins 3 h.

    Si un match dû n'a pas encore son résultat en base, le jour est resynchronisé d'abord (un
    appel, mis en cache une heure par le fournisseur).
    """
    when = now or clock.now()

    async def body(info: dict[str, Any]) -> None:
        if provider is not None:
            try:
                await _resync_due_days(sessions, provider, when, info)
            except QuotaExceeded:
                info["resync"] = "paused"  # quota : on règle quand même ce qui est en base
                info.pop("status", None)
        info.update(await schedule.settle(sessions, now=now))

    return await locked(sessions, "settle", body)


async def _resync_due_days(
    sessions: Sessions, provider: ApiSportsProvider, when: datetime, info: dict[str, Any]
) -> None:
    """Resynchronise les jours dont un match pronostiqué attend encore son résultat.

    Seulement les matchs qui ont un pronostic dans le journal, jamais un statut figé
    (reporté, interrompu...), et au plus une fois toutes les 3 h par jour : un match bloqué
    chez le fournisseur ne vide pas le quota.
    """
    async with sessions() as session:
        kickoffs = set(
            (
                await session.execute(
                    select(Fixture.kickoff_at)
                    .join(Prediction, Prediction.fixture_id == Fixture.id)
                    .where(
                        Fixture.kickoff_at + settlement.SETTLE_DELAY <= when,
                        Fixture.kickoff_at > when - timedelta(days=2),
                        Fixture.status.not_in(settlement.FINISHED),
                        Fixture.status.not_in(FROZEN_STATUSES),
                    )
                )
            ).scalars()
        )
        recent = set(
            (
                await session.execute(
                    select(JobRun.details["date"].astext).where(
                        JobRun.job_name == "sync_fixtures_by_date",
                        JobRun.status == "success",
                        JobRun.started_at > clock.real_now() - RESYNC_EVERY,
                    )
                )
            ).scalars()
        )
    for day in sorted({k.astimezone(UTC).date() for k in kickoffs}):
        if day.isoformat() in recent:
            info.setdefault("resync_skipped", []).append(day.isoformat())
            continue
        await _each(
            info,
            f"fixtures:{day.isoformat()}",
            lambda day=day: sync.sync_fixtures_by_date(sessions, provider, day),  # type: ignore[misc]
        )


async def seal(sessions: Sessions, *, now: datetime | None = None) -> dict[str, Any]:
    """00:05 UTC : hash du (des) jour(s) écoulé(s) ; un jour scellé ne l'est qu'une fois."""

    async def body(info: dict[str, Any]) -> None:
        info.update(await schedule.seal(sessions, now=now))

    return await locked(sessions, "seal", body)


async def publish_hashes(
    sessions: Sessions, publisher: GitHubLedgerPublisher | None
) -> dict[str, Any]:
    """00:20 UTC : copie publique des jours scellés (dépôt `statpulse-ledger`, ADR 0010)."""
    if publisher is None:
        return {"status": "disabled"}

    async def body(info: dict[str, Any]) -> None:
        try:
            info.update(await ledger_publication.publish_pending(sessions, publisher))
        except LedgerPublishConflict as exc:
            info["status"] = "failed"  # alerte : le dépôt public contredit la base
            info["error"] = str(exc)
        except ProviderError as exc:
            info["status"] = "paused"  # GitHub indisponible : reprise à la prochaine exécution
            info["error"] = str(exc)

    return await locked(sessions, "publish_hashes", body)


# --------------------------------------------------------------------------- notifications


async def send_notifications(
    sessions: Sessions, client: ExpoPushClient | None, *, now: datetime | None = None
) -> dict[str, Any]:
    """Toutes les 5 min (démo : chaque minute, horloge simulée) ; ADR 0011."""
    if client is None:
        return {"status": "disabled"}

    async with sessions() as session:
        mode = await ledger.chain_mode(session)

    async def body(info: dict[str, Any]) -> None:
        try:
            info.update(await notifications.run(sessions, client, now=now))
        except ProviderError as exc:
            info["status"] = "paused"  # Expo indisponible : tout reste en attente
            info["error"] = str(exc)

    return await locked(sessions, f"send_notifications:{mode}", body)


# --------------------------------------------------------------------------- rattrapage


async def catch_up(
    sessions: Sessions, provider: ApiSportsProvider | None, *, now: datetime | None = None
) -> dict[str, Any]:
    """Au démarrage du worker : règlement et scellement de tout ce qui est dû (idempotents).

    Une échéance manquée pendant un arrêt est ainsi rattrapée sans attendre la suivante ; la
    ligne `job_runs` « catch_up » garde la date du dernier succès de chacune.
    """

    async def body(info: dict[str, Any]) -> None:
        async with sessions() as session:
            rows = await session.execute(
                select(JobRun.job_name, func.max(JobRun.finished_at))
                .where(JobRun.job_name.in_(("settle", "seal")), JobRun.status == "success")
                .group_by(JobRun.job_name)
            )
            last: dict[str, datetime | None] = {name: at for name, at in rows.all()}
        info["last_success"] = {
            name: (at.isoformat() if (at := last.get(name)) else None)
            for name in ("settle", "seal")
        }
        info["settle"] = await settle(sessions, provider, now=now)
        info["seal"] = await seal(sessions, now=now)

    return await locked(sessions, "catch_up", body)


# --------------------------------------------------------------------------- réentraînement


@dataclass(frozen=True)
class BacktestMetrics:
    log_loss: float
    calibration_gap_points: float
    matches: int


def may_deploy(current: BacktestMetrics, candidate: BacktestMetrics) -> bool:
    """Règle 6 : un nouveau modèle ne se déploie que s'il ne dégrade ni la log loss ni la
    calibration, sur au moins autant de matchs que le backtest de référence."""
    return (
        candidate.matches >= current.matches
        and candidate.log_loss <= current.log_loss
        and candidate.calibration_gap_points <= current.calibration_gap_points
    )


async def weekly_retrain(sessions: Sessions, *, enabled: bool) -> dict[str, Any]:
    """Réentraînement hebdomadaire : préparé, désactivé (`STATPULSE_RETRAIN_ENABLED`).

    Le moteur s'entraîne déjà à chaque pronostic sur les données d'avant `as_of` : ce que cette
    tâche changera, ce sont les paramètres (demi-vie, poids, température). Elle devra produire
    un backtest documenté (`research/`) puis appeler `may_deploy` avant toute nouvelle
    version ; tant que ce backtest n'est pas branché, même activée, elle ne déploie rien.
    """
    if not enabled:
        return {"status": "disabled"}

    async def body(info: dict[str, Any]) -> None:
        info["status"] = "skipped"
        info["reason"] = "backtest de validation non branché : aucun déploiement"

    return await locked(sessions, "weekly_retrain", body)
