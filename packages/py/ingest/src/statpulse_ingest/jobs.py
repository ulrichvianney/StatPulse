"""Trace d'exécution des tâches dans `job_runs` (début, fin, statut, compteurs, erreur)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core.models import JobRun, utcnow
from statpulse_providers import QuotaExceeded


@asynccontextmanager
async def track_job(
    sessions: async_sessionmaker[AsyncSession], name: str, details: dict[str, Any] | None = None
) -> AsyncIterator[dict[str, Any]]:
    """Écrit une ligne `running`, la clôt en `success`, `paused` ou `failed`.

    Le corps remplit le dictionnaire yielded (compteurs) ; `details["status"] = "paused"`
    marque un arrêt propre. Un `QuotaExceeded` clôt aussi en `paused` (puis remonte) ; toute
    autre exception clôt en `failed` puis remonte.
    """
    async with sessions() as session, session.begin():
        run = JobRun(job_name=name, status="running", details=dict(details or {}))
        session.add(run)
        await session.flush()
        run_id = run.id
    info: dict[str, Any] = dict(details or {})
    try:
        yield info
    except QuotaExceeded as exc:
        # Quota atteint : arrêt attendu, pas une panne. La tâche pourra reprendre plus tard.
        await _close(sessions, run_id, "paused", info, error=f"QuotaExceeded: {exc}")
        raise
    except BaseException as exc:
        await _close(sessions, run_id, "failed", info, error=f"{type(exc).__name__}: {exc}")
        raise
    status = str(info.pop("status", "success"))
    await _close(sessions, run_id, status, info)


async def _close(
    sessions: async_sessionmaker[AsyncSession],
    run_id: int,
    status: str,
    details: dict[str, Any],
    error: str | None = None,
) -> None:
    async with sessions() as session, session.begin():
        await session.execute(
            update(JobRun)
            .where(JobRun.id == run_id)
            .values(status=status, finished_at=utcnow(), details=details, error=error)
        )
