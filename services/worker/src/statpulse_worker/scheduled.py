"""Tâches planifiées du worker (Celery Beat, activable par `STATPULSE_BEAT_ENABLED`).

Chaque tâche :
- prend un verrou PostgreSQL propre à son nom (`pg_try_advisory_lock`) : une seule exécution
  à la fois, même avec plusieurs workers ; une exécution qui trouve le verrou pris s'arrête ;
- est tracée dans `job_runs` (`track_job`) ;
- est idempotente : deux exécutions = un seul effet (gardes du journal, règlement unique,
  scellement unique, cache fournisseur) ;
- respecte le quota du fournisseur : `QuotaExceeded` met la tâche en pause proprement
  (`job_runs.status = paused`) au lieu d'échouer.

Les heures : synchronisation de nuit 03:00 UTC (avec le détail des matchs terminés, plan Pro),
pronostics J-1 18:00 UTC, recalcul H-45 toutes les 5 min (précédé des compositions officielles,
plan Pro), relevé des cotes toutes les 15 min (plan Pro, CLV interne), règlement toutes les
15 min (3 h après le coup d'envoi), scellement 00:05 UTC.
"""

from __future__ import annotations

import asyncio
import calendar
import hashlib
import logging
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import and_, delete, func, literal, or_, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core import clock
from statpulse_core.models import Feedback, Fixture, JobRun, Lineup, OddsSnapshot, Prediction
from statpulse_engine import ledger, schedule, settlement
from statpulse_ingest import ledger_publication, logos, sync
from statpulse_ingest.jobs import track_job
from statpulse_providers import ApiSportsProvider, Plan, ProviderError, QuotaExceeded
from statpulse_providers.config import API_SPORTS_COMPETITIONS, api_sports_season, season_start
from statpulse_providers.expo_push import ExpoPushClient
from statpulse_providers.github_ledger import GitHubLedgerPublisher, LedgerPublishConflict
from statpulse_worker import notifications

Sessions = async_sessionmaker[AsyncSession]
log = logging.getLogger("statpulse.worker")
NIGHT_MAX_AGE = timedelta(hours=20)  # absences relues chaque nuit (le cache sinon n'expire pas)
RESYNC_EVERY = timedelta(hours=3)
FROZEN_STATUSES = ("PST", "CANC", "ABD", "AWD", "WO", "SUSP", "INT")
NOT_STARTED = ("NS", "TBD")
# Compositions officielles : publiées environ une heure avant le coup d'envoi ; relues à chaque
# passage du recalcul (toutes les 5 min) tant qu'une équipe n'a pas la sienne.
LINEUPS_AHEAD = timedelta(minutes=60)
LINEUPS_MAX_AGE = timedelta(minutes=4)
# Temps maximal (s) des appels fournisseur qui précèdent un travail en base : compositions avant
# le recalcul H-45 (tâche de 240 s), resynchronisation avant le règlement (tâche de 600 s).
LINEUPS_BUDGET = 60.0
RESYNC_BUDGET = 180.0
# Logos des équipes qui jouent dans la semaine (drapeau `team_logos_enabled`), en dernier dans
# la synchronisation de nuit, même en plan gratuit : les images ne passent pas par le quota.
LOGOS_BUDGET = 120.0
LOGOS_PER_NIGHT = 60
LOGOS_DAYS = 7
# Cotes (CLV interne) : un premier relevé au créneau des pronostics J-1 (18:00 UTC, matchs du
# lendemain ; un match du jour sans relevé est rattrapé au passage suivant), puis la clôture
# dans le dernier quart d'heure avant le coup d'envoi : Beat passe toutes les 15 min, donc une
# fois dans cette fenêtre. Une réponse vide (cotes pas encore ouvertes) n'écrit rien et reste en
# cache : redemandée au plus toutes les 6 h pour le premier relevé.
ODDS_OPENING_HOUR = 18  # créneau de `day_before` (app.py)
ODDS_OPENING_MAX_AGE = timedelta(hours=6)
ODDS_CLOSING_AHEAD = timedelta(minutes=15)
ODDS_CLOSING_MAX_AGE = timedelta(minutes=10)


# Bascule de saison au 1er juillet : la première semaine, la saison qui vient de finir est encore
# détaillée la nuit (un match du 30 juin est lu le 1er juillet).
SEASON_OVERLAP = timedelta(days=7)


def is_pro(provider: ApiSportsProvider | None) -> bool:
    """Plan Pro : détail des matchs, compositions et cotes de la saison en cours."""
    return provider is not None and provider.plan is Plan.PRO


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
    """Résultats de la veille, calendrier du jour et du lendemain, absences de la saison, puis,
    avec le plan Pro :
    - détail des matchs terminés (tirs cadrés, compositions, stats joueurs par match) ; il vient
      après les matchs du jour, qui font passer ceux de la veille à « terminé ». Sans lui, le
      modèle C compterait les nouveaux matchs sur les buts seuls (ADR 0016). La première semaine
      de juillet, la saison qui vient de finir est encore détaillée (match du 30 juin) ;
    - stats joueurs de la saison précédente, qui donnent l'importance des absents (saison N-1) :
      relues une fois après la fin de la saison, puis lues du cache.
    Enfin, si le drapeau `team_logos_enabled` est activé quelque part, les logos manquants des
    équipes qui jouent dans la semaine (au plus `LOGOS_BUDGET` secondes, jamais un échec).
    """
    real_now = now or clock.real_now()
    today = real_now.astimezone(UTC).date()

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
        if info.get("status") == "failed":
            return  # clé refusée : inutile d'insister
        if is_pro(provider):  # plan gratuit : pas de détail
            await pro_details(info)
        await _bounded(
            info,
            LOGOS_BUDGET,
            lambda: _logos_step(sessions, provider, real_now, info),
            status="logos_status",
            error="logos_error",
        )

    async def pro_details(info: dict[str, Any]) -> None:
        season = api_sports_season(today)
        detailed = sorted({api_sports_season(today - SEASON_OVERLAP), season})
        for year in detailed:
            for comp in API_SPORTS_COMPETITIONS:
                await _each(
                    info,
                    f"details:{comp.api_sports_id}/{year}",
                    lambda c=comp.api_sports_id, y=year: sync.sync_fixture_details(  # type: ignore[misc]
                        sessions, provider, c, y
                    ),
                )
        # une réponse en cache lue avant la fin de la saison précédente est redemandée
        since_end = real_now - season_start(season)
        for comp in API_SPORTS_COMPETITIONS:
            await _each(
                info,
                f"player_stats:{comp.api_sports_id}/{season - 1}",
                lambda c=comp.api_sports_id: sync.sync_player_stats(  # type: ignore[misc]
                    sessions, provider, c, season - 1, max_age=since_end
                ),
            )

    return await locked(sessions, "night_sync", body)


async def _logos_step(
    sessions: Sessions, provider: ApiSportsProvider, when: datetime, info: dict[str, Any]
) -> None:
    async with sessions() as session:
        enabled = await logos.logos_enabled(session)
    if not enabled:
        info["logos_status"] = "disabled"
        return
    run = await logos.sync_team_logos(
        sessions, provider, now=when, days=LOGOS_DAYS, limit=LOGOS_PER_NIGHT
    )
    info["logos"] = run.summary()
    info["logos_status"] = run.stopped or "ok"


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


async def near_kickoff(
    sessions: Sessions,
    provider: ApiSportsProvider | None = None,
    *,
    now: datetime | None = None,
    refresh_plan: bool = False,
) -> dict[str, Any]:
    """Toutes les 5 min : compositions officielles (plan Pro), puis recalcul des matchs qui
    commencent dans les 45 min.

    Une ligne `supersede` n'est écrite que si une probabilité 1N2 bouge d'au moins 0,5 point ;
    sinon rien. Les compositions sont lues avant le recalcul : un recalcul qui publie les voit
    (`data_quality.lineups_known`), mais elles ne changent jamais les probabilités (règle 6),
    donc ne déclenchent pas à elles seules de publication. Quota atteint, fournisseur en erreur
    ou muet : le recalcul se fait quand même, les compositions (lecture du plan comprise,
    `refresh_plan`) ayant au plus `LINEUPS_BUDGET` secondes. Plan gratuit : pas de compositions.
    """

    async def body(info: dict[str, Any]) -> None:
        if provider is not None:
            await _bounded(
                info,
                LINEUPS_BUDGET,
                lambda: _lineups_step(
                    sessions, provider, now or clock.real_now(), info, refresh_plan
                ),
                status="lineups_status",
                error="lineups_error",
            )
        info.update(await schedule.recalc_near_kickoff(sessions, now=now))

    return await locked(sessions, "near_kickoff", body)


async def _bounded(
    info: dict[str, Any],
    budget: float,
    call: Callable[[], Awaitable[None]],
    *,
    status: str,
    error: str,
) -> None:
    """Appels fournisseur d'une étape préalable, en `budget` secondes au plus : quota atteint,
    erreur ou délai dépassé sont notés sous `status` (motif de l'erreur sous `error`), et la
    tâche continue (travail en base). Toute autre erreur de l'étape (réponse de forme
    inattendue, interblocage en base...) est journalisée et notée de même : elle ne fait jamais
    tomber le travail qui suit."""
    try:
        async with asyncio.timeout(budget):
            await call()
    except TimeoutError:
        info[status] = "timeout"
    except QuotaExceeded:
        info[status] = "paused"
    except ProviderError as exc:
        info.update({status: "error", error: str(exc)})
    except Exception as exc:
        log.exception("étape préalable %s : erreur inattendue", status)
        info.update({status: "error", error: f"{type(exc).__name__}: {exc}"})


async def _lineups_step(
    sessions: Sessions,
    provider: ApiSportsProvider,
    when: datetime,
    info: dict[str, Any],
    refresh_plan: bool,
) -> None:
    if refresh_plan:
        await provider.refresh_status()  # /status : ne consomme rien
    if is_pro(provider):
        await _lineups_before_kickoff(sessions, provider, when, info)


async def _lineups_before_kickoff(
    sessions: Sessions, provider: ApiSportsProvider, when: datetime, info: dict[str, Any]
) -> None:
    """Détail (`ids`) des matchs qui commencent dans l'heure et dont une équipe au moins n'a pas
    encore sa composition. Le détail lu avant le match est relu après sa fin (night_sync)."""
    teams_known = (
        select(func.count(func.distinct(Lineup.team_id)))
        .where(Lineup.fixture_id == Fixture.id)
        .scalar_subquery()
    )
    async with sessions() as session:
        api_ids = [
            int(i)
            for i in (
                await session.execute(
                    select(Fixture.api_sports_id)
                    .where(
                        Fixture.kickoff_at > when,
                        Fixture.kickoff_at <= when + LINEUPS_AHEAD,
                        Fixture.status.in_(NOT_STARTED),
                        teams_known < 2,
                    )
                    .order_by(Fixture.kickoff_at, Fixture.api_sports_id)
                )
            ).scalars()
        ]
    if not api_ids:
        return
    counts: Counter[str] = Counter()
    try:
        await sync.fetch_details(sessions, provider, api_ids, counts, max_age=LINEUPS_MAX_AGE)
    finally:
        info["lineups"] = {"requested": len(api_ids), **counts}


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
            # quota, panne ou délai dépassé : on règle quand même ce qui est en base
            await _bounded(
                info,
                RESYNC_BUDGET,
                lambda: _resync_due_days(sessions, provider, when, info),
                status="resync",
                error="resync_error",
            )
            if info.get("resync") == "paused":
                info.pop("status", None)  # posé par _each : le règlement, lui, n'est pas en pause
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


# --------------------------------------------------------------------------- confidentialité


def months_before(moment: datetime, months: int) -> datetime:
    """Même jour et même heure `months` mois plus tôt (dernier jour du mois s'il n'existe pas)."""
    year, month = divmod(moment.year * 12 + moment.month - 1 - months, 12)
    day = min(moment.day, calendar.monthrange(year, month + 1)[1])
    return moment.replace(year=year, month=month + 1, day=day)


async def purge_feedback(
    sessions: Sessions, *, months: int, now: datetime | None = None
) -> dict[str, Any]:
    """02:30 UTC : supprime les avis reçus il y a plus de `months` mois, capture comprise
    (même ligne). Idempotente : une seconde exécution ne trouve plus rien.

    `created_at` est en heure réelle (écrit par l'API) : l'horloge de l'application est bornée
    par l'heure du système, pour qu'une horloge démo ou pilotée réglée dans le futur ne
    supprime jamais un avis trop tôt."""
    before = months_before(now or min(clock.now(), clock.wall_now()), months)

    async def body(info: dict[str, Any]) -> None:
        async with sessions() as session, session.begin():
            gone = await session.scalars(
                delete(Feedback).where(Feedback.created_at < before).returning(Feedback.id)
            )
            info["deleted"] = len(gone.all())
        info["before"] = before.isoformat()

    return await locked(sessions, "purge_feedback", body)


# --------------------------------------------------------------------------- cotes


async def odds_due(session: AsyncSession, when: datetime) -> tuple[list[int], list[int]]:
    """Ids API-Sports des matchs à relever : (premier relevé, clôture).

    Premier relevé : aucun relevé encore, match du jour (UTC) ou, à partir de 18:00 UTC, du
    lendemain. Clôture : coup d'envoi dans le quart d'heure, aucun relevé pris depuis le début
    de ce quart d'heure.
    """
    utc = when.astimezone(UTC)
    days = 2 if utc.hour >= ODDS_OPENING_HOUR else 1
    horizon = datetime.combine(utc.date() + timedelta(days=days), time.min, tzinfo=UTC)
    last = (
        select(func.max(OddsSnapshot.captured_at))
        .where(OddsSnapshot.fixture_id == Fixture.id)
        .scalar_subquery()
    )
    closing = and_(
        Fixture.kickoff_at <= when + ODDS_CLOSING_AHEAD,
        or_(last.is_(None), last < Fixture.kickoff_at - literal(ODDS_CLOSING_AHEAD)),
    )
    rows = await session.execute(
        select(Fixture.api_sports_id, closing)
        .where(
            Fixture.status.in_(NOT_STARTED),
            Fixture.kickoff_at > when,
            or_(and_(Fixture.kickoff_at < horizon, last.is_(None)), closing),
        )
        .order_by(Fixture.kickoff_at, Fixture.api_sports_id)
    )
    opening_ids: list[int] = []
    closing_ids: list[int] = []
    for api_id, is_closing in rows.all():
        (closing_ids if is_closing else opening_ids).append(int(api_id))
    return opening_ids, closing_ids


async def odds_snapshots(
    sessions: Sessions, provider: ApiSportsProvider | None, *, now: datetime | None = None
) -> dict[str, Any]:
    """Toutes les 15 min (plan Pro) : cotes 1N2 de chaque match au créneau des pronostics J-1,
    puis dans le dernier quart d'heure avant le coup d'envoi (clôture). Pour le CLV interne
    seulement : jamais affichées, ni par l'API ni par l'app (ADR 0016). Les cotes n'entrent pas
    dans le moteur. Des relevés en erreur sans aucune réponse reçue du fournisseur pendant le
    passage (une réponse reprise du cache ne compte pas) : la tâche échoue, la surveillance
    alerte."""
    when = now or clock.real_now()

    async def body(info: dict[str, Any]) -> None:
        if provider is None or not is_pro(provider):
            info.update(
                status="skipped", reason="plan gratuit : pas de cotes de la saison en cours"
            )
            return
        async with sessions() as session:
            opening_ids, closing_ids = await odds_due(session, when)
        info.update(opening=len(opening_ids), closing=len(closing_ids))
        tried = failed = received = 0
        for label, ids, max_age in (
            ("closing", closing_ids, ODDS_CLOSING_MAX_AGE),
            ("opening", opening_ids, ODDS_OPENING_MAX_AGE),
        ):
            if not ids:
                continue
            try:
                done = await sync.snapshot_odds(sessions, provider, ids, max_age=max_age)
            except QuotaExceeded:
                info["status"] = "paused"
                raise
            info[f"odds:{label}"] = done
            tried += done.get("read", 0) + done.get("errors", 0)
            failed += done.get("errors", 0)
            received += done.get("received", 0)
        if failed and not received:
            info["status"] = "failed"
            info["error"] = (
                f"{failed} relevé(s) de cotes sur {tried} en erreur, aucune réponse reçue du"
                " fournisseur"
            )

    return await locked(sessions, "odds_snapshots", body)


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
