"""Surveillance d'exploitation (docs/adr/0015) : tâche `statpulse.watchdog`, toutes les 5 min.

Contrôles, sur la chaîne de production et en heure réelle :
- tâches planifiées actives (`STATPULSE_BEAT_ENABLED`) : dernière exécution en échec ou
  interrompue, ou aucune exécution depuis trop longtemps (publication et réentraînement ignorés
  quand ils sont désactivés). Sans tâches planifiées (serveur de production avant la reprise
  de l'historique), seuls les contrôles suivants tournent ;
- tâches planifiées actives : plus de 5 % des matchs terminés de la semaine sans tirs cadrés
  des deux équipes (détail non lu : plan expiré, night_sync en panne), saisons dont le
  fournisseur ne fournit pas les statistiques exclues. Le modèle C les compte alors sur les
  buts seuls, sans que `data_quality` le dise (ADR 0016) ;
- quota API-Sports utilisé au-delà de `ALERT_QUOTA_THRESHOLD` (80 % par défaut) ;
- jour UTC écoulé qui a des lignes au journal mais n'est pas scellé (après 00:45 UTC) ;
- jour scellé non publié dans le dépôt public, si la publication est configurée (après
  01:15 UTC) ;
- disque occupé au-delà de `ALERT_DISK_THRESHOLD` (80 % par défaut).

Chaque problème a une clé stable : alerte à la première détection, rappel au plus toutes les
`ALERT_REPEAT_HOURS` tant qu'il dure, message « résolu » quand il disparaît (état dans Redis).
Les alertes partent par e-mail (`ALERT_EMAIL_TO`, SMTP de docs/adr/0014) et par Telegram, chaque
voie indépendamment ; tant qu'aucune n'a abouti, l'alerte repart au passage suivant. Essai des
voies : `python -m statpulse_worker.watchdog --test`.

Enfin, battement de cœur vers `MONITOR_HEARTBEAT_URL` : s'il cesse (worker, Beat, Redis, base
ou serveur arrêtés), c'est le service externe qui alerte. Le battement signifie « la
surveillance tourne », pas « tout va bien » : les problèmes passent par les alertes.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Protocol

import httpx
from sqlalchemy import and_, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core import clock
from statpulse_core.models import Fixture, JobRun, Season, TeamMatchStat
from statpulse_core.settings import Settings, get_settings
from statpulse_ingest.normalize import FINISHED, covers
from statpulse_providers import ProviderError
from statpulse_providers.config import API_SPORTS_DEFAULT_DAILY_LIMIT
from statpulse_providers.heartbeat import ping
from statpulse_providers.mailer import Email, Mailer, SmtpMailer
from statpulse_providers.quota import QuotaGuard
from statpulse_providers.telegram import TelegramClient

Sessions = async_sessionmaker[AsyncSession]
log = logging.getLogger("statpulse.worker.watchdog")

# Intervalle maximal entre deux exécutions de chaque tâche planifiée (app.PRODUCTION_SCHEDULE,
# marge comprise) et cadence affichée dans l'alerte.
EXPECTED: dict[str, tuple[timedelta, str]] = {
    "near_kickoff": (timedelta(minutes=20), "toutes les 5 min"),
    "odds_snapshots": (timedelta(minutes=45), "toutes les 15 min"),
    "settle": (timedelta(minutes=45), "toutes les 15 min"),
    "night_sync": (timedelta(hours=26), "chaque nuit à 03:00 UTC"),
    "day_before": (timedelta(hours=26), "chaque jour à 18:00 UTC"),
    "seal": (timedelta(hours=26), "chaque jour à 00:05 UTC"),
    "publish_hashes": (timedelta(hours=26), "chaque jour à 00:20 UTC"),
    "weekly_retrain": (timedelta(days=8), "chaque lundi à 04:00 UTC"),
}
SEAL_DEADLINE = time(0, 45)  # scellement à 00:05 UTC (rattrapé au démarrage du worker)
PUBLISH_DEADLINE = time(1, 15)  # publication à 00:20 UTC
LOOKBACK_DAYS = 7
# Au-delà, une exécution encore « running » a été interrompue (limite de temps, arrêt du
# worker) : la plus longue limite des tâches planifiées est de 31 min (weekly_retrain).
RUNNING_LIMIT = timedelta(hours=1)
# Détail des matchs : lu la nuit qui suit le match (03:00 UTC) ; contrôlé sur la semaine, une
# fois passé ce délai, au-delà de la part tolérée par la porte de couverture (data-report).
DETAILS_WINDOW = timedelta(days=7)
DETAILS_GRACE = timedelta(hours=30)
DETAILS_MISSING_SHARE = 0.05


@dataclass(frozen=True)
class Problem:
    key: str  # stable tant que le problème dure : rappels et message « résolu »
    message: str


@dataclass
class Outcome:
    new: list[Problem] = field(default_factory=list)
    repeated: list[Problem] = field(default_factory=list)
    resolved: list[str] = field(default_factory=list)
    # écritures de l'état, appliquées par `commit` une fois l'alerte partie
    saves: dict[str, dict[str, str]] = field(default_factory=dict)
    drops: list[str] = field(default_factory=list)

    @property
    def any(self) -> bool:
        return bool(self.new or self.repeated or self.resolved)


# --------------------------------------------------------------------------- mise en forme


def _when(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _age(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    if minutes < 120:
        return f"{minutes} min"
    hours = minutes // 60
    if hours < 48:
        return f"{hours} h"
    return f"{hours // 24} j"


def _percent(ratio: float) -> str:
    return f"{round(ratio * 100)} %"


# --------------------------------------------------------------------------- contrôles


async def check_jobs(
    session: AsyncSession,
    now: datetime,
    watching_since: datetime,
    *,
    disabled: frozenset[str] = frozenset(),
) -> list[Problem]:
    """Dernière exécution de chaque tâche planifiée : en échec, interrompue, ou trop ancienne.

    `watching_since` (première exécution de la surveillance) évite de signaler « jamais
    exécutée » une tâche qui n'a pas encore eu l'occasion de tourner après une installation.
    `disabled` : tâches désactivées par la configuration, qui ne laissent aucune exécution.
    """
    watched = [name for name in EXPECTED if name not in disabled]
    newest = (
        select(JobRun.job_name, func.max(JobRun.started_at).label("started_at"))
        .where(JobRun.job_name.in_(watched))
        .group_by(JobRun.job_name)
        .subquery()
    )
    latest = {
        run.job_name: run
        for run in (
            await session.execute(
                select(JobRun)
                .join(
                    newest,
                    and_(
                        JobRun.job_name == newest.c.job_name,
                        JobRun.started_at == newest.c.started_at,
                    ),
                )
                .order_by(JobRun.id)
            )
        ).scalars()
    }
    problems: list[Problem] = []
    for name in watched:
        max_age, cadence = EXPECTED[name]
        run = latest.get(name)
        if run is not None and run.status == "failed":
            # motif : exception levée (`error`), sinon celui que la tâche a noté (`details`)
            reason = run.error or str((run.details or {}).get("error") or "") or "erreur inconnue"
            first_line = reason.splitlines()[0][:200]
            problems.append(
                Problem(
                    f"job-failed:{name}",
                    f"Tâche « {name} » en échec ({_when(run.started_at)}) : {first_line}",
                )
            )
        if run is not None and run.status == "running" and now - run.started_at > RUNNING_LIMIT:
            problems.append(
                Problem(
                    f"job-stuck:{name}",
                    f"Tâche « {name} » démarrée le {_when(run.started_at)} et jamais terminée"
                    " (interrompue : limite de temps ou arrêt du worker).",
                )
            )
        last = run.started_at if run is not None else None
        if now - (last or watching_since) > max_age:
            since = f"depuis {_age(now - last)}" if last else "depuis la mise en service"
            problems.append(
                Problem(
                    f"job-missing:{name}",
                    f"Tâche « {name} » : aucune exécution {since} (attendue {cadence}).",
                )
            )
    return problems


async def check_ledger(session: AsyncSession, now: datetime, *, publication: bool) -> list[Problem]:
    """Jours écoulés du journal de production non scellés, ou scellés mais non publiés."""
    today = now.astimezone(UTC).date()
    yesterday = today - timedelta(days=1)
    start = today - timedelta(days=LOOKBACK_DAYS)
    bounds = {
        "start": datetime.combine(start, time(), UTC),
        "end": datetime.combine(today, time(), UTC),
    }
    unsealed: list[date] = list(
        (
            await session.execute(
                text(
                    "SELECT DISTINCT (created_at AT TIME ZONE 'UTC')::date FROM prediction_ledger"
                    " WHERE created_at >= :start AND created_at < :end"
                    " EXCEPT SELECT day FROM ledger_daily_hashes ORDER BY 1"
                ).bindparams(**bounds)
            )
        ).scalars()
    )
    late = now.astimezone(UTC).time()
    problems = [
        Problem(f"unsealed:{day}", f"Journal : le {day} n'est pas scellé.")
        for day in unsealed
        if day < yesterday or late >= SEAL_DEADLINE
    ]
    if publication:
        unpublished: list[date] = list(
            (
                await session.execute(
                    text(
                        "SELECT h.day FROM ledger_daily_hashes h"
                        " LEFT JOIN ledger_publications p ON p.day = h.day"
                        " WHERE h.day >= :start AND h.day < :today AND p.day IS NULL"
                        " ORDER BY h.day"
                    ).bindparams(start=start, today=today)
                )
            ).scalars()
        )
        problems += [
            Problem(
                f"unpublished:{day}",
                f"Journal : le {day} est scellé mais pas publié dans le dépôt public.",
            )
            for day in unpublished
            if day < yesterday or late >= PUBLISH_DEADLINE
        ]
    return problems


async def check_details(session: AsyncSession, now: datetime) -> list[Problem]:
    """Matchs terminés de la semaine sans tirs cadrés des deux équipes, au-delà de 5 %.

    Les saisons dont le fournisseur dit ne pas fournir les statistiques de match ne comptent
    pas (comme dans `data-report`) : la donnée n'existe pas.
    """
    sot_teams = (
        select(func.count())
        .where(TeamMatchStat.fixture_id == Fixture.id, TeamMatchStat.shots_on_target.is_not(None))
        .scalar_subquery()
    )
    missing = sot_teams < 2
    rows = (
        await session.execute(
            select(
                Season.coverage,
                func.count(),
                func.count().filter(missing),
                func.min(Fixture.kickoff_at).filter(missing),
            )
            .outerjoin(Season, Season.id == Fixture.season_id)
            .where(
                Fixture.status.in_(sorted(FINISHED)),
                Fixture.kickoff_at >= now - DETAILS_GRACE - DETAILS_WINDOW,
                Fixture.kickoff_at < now - DETAILS_GRACE,
            )
            .group_by(Season.id)
        )
    ).all()
    covered = [r for r in rows if covers(r[0], "statistics") is not False]
    finished = sum(r[1] for r in covered)
    without = sum(r[2] for r in covered)
    if not without or without / finished <= DETAILS_MISSING_SHARE:
        return []
    oldest = min(r[3] for r in covered if r[3] is not None)
    return [
        Problem(
            "details-missing",
            f"Détail des matchs : {without} match(s) terminé(s) sur {finished} cette semaine sans"
            f" tirs cadrés (le plus ancien : {_when(oldest)}). Le modèle les compte sur les buts"
            " seuls. Un match lu sans tirs cadrés est relu une fois la nuit suivante : si l'alerte"
            " dure, vérifier le plan API-Sports (provider status) et la tâche night_sync.",
        )
    ]


async def check_quota(sessions: Sessions, settings: Settings, now: datetime) -> list[Problem]:
    """Part du quota API-Sports du jour déjà utilisée (sans appel réseau)."""
    plan = settings.api_sports_plan.lower()
    default = settings.api_sports_daily_limit or API_SPORTS_DEFAULT_DAILY_LIMIT.get(plan, 100)
    day = now.astimezone(UTC).date()
    guard = QuotaGuard(
        sessions,
        "api_sports",
        default_limit=default,
        reserve_fraction=settings.provider_quota_reserve,
        today=lambda: day,
    )
    remaining, limit = await guard.remaining()
    if limit <= 0:
        return []
    used = (limit - remaining) / limit
    if used < settings.alert_quota_threshold:
        return []
    return [
        Problem(
            f"quota:{day}",
            f"Quota API-Sports : {_percent(used)} utilisé aujourd'hui"
            f" ({limit - remaining} requêtes sur {limit}).",
        )
    ]


def check_disk(
    settings: Settings, usage: Callable[[str], Any] = shutil.disk_usage
) -> list[Problem]:
    """Disque du serveur (le système de fichiers du conteneur est celui de l'hôte)."""
    try:
        total, used, free = usage(settings.alert_disk_path)[:3]
    except OSError as exc:
        log.warning("disque illisible (%s) : %s", settings.alert_disk_path, type(exc).__name__)
        return []
    if total <= 0 or used / total < settings.alert_disk_threshold:
        return []
    free_gb = f"{free / 1e9:.1f}".replace(".", ",")
    return [Problem("disk", f"Disque : {_percent(used / total)} occupé ({free_gb} Go libres).")]


# --------------------------------------------------------------------------- état des alertes


class AlertState(Protocol):
    async def since(self, now: datetime) -> datetime:
        """Première exécution de la surveillance (enregistrée au premier appel)."""
        ...

    async def active(self) -> dict[str, dict[str, str]]: ...

    async def save(self, key: str, value: dict[str, str]) -> None: ...

    async def drop(self, key: str) -> None: ...


class MemoryAlertState:
    def __init__(self) -> None:
        self.started: datetime | None = None
        self.alerts: dict[str, dict[str, str]] = {}

    async def since(self, now: datetime) -> datetime:
        if self.started is None:
            self.started = now
        return self.started

    async def active(self) -> dict[str, dict[str, str]]:
        return dict(self.alerts)

    async def save(self, key: str, value: dict[str, str]) -> None:
        self.alerts[key] = dict(value)

    async def drop(self, key: str) -> None:
        self.alerts.pop(key, None)


def _text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value


class RedisAlertState:
    """État partagé dans Redis (`statpulse:watchdog:*`) : survit aux redémarrages du worker."""

    SINCE = "statpulse:watchdog:since"
    ACTIVE = "statpulse:watchdog:active"

    def __init__(self, url: str) -> None:
        import redis.asyncio as redis

        self.redis = redis.Redis.from_url(url)

    async def aclose(self) -> None:
        await self.redis.aclose()

    async def since(self, now: datetime) -> datetime:
        await self.redis.set(self.SINCE, now.isoformat(), nx=True)
        stored = await self.redis.get(self.SINCE)
        return datetime.fromisoformat(_text(stored)) if stored else now

    async def active(self) -> dict[str, dict[str, str]]:
        raw = await self.redis.hgetall(self.ACTIVE)
        return {_text(k): json.loads(v) for k, v in raw.items()}

    async def save(self, key: str, value: dict[str, str]) -> None:
        await self.redis.hset(self.ACTIVE, key, json.dumps(value))

    async def drop(self, key: str) -> None:
        await self.redis.hdel(self.ACTIVE, key)


async def evaluate(
    problems: list[Problem], state: AlertState, now: datetime, repeat: timedelta
) -> Outcome:
    """Nouveaux problèmes, rappels dus, problèmes résolus. L'état ne change qu'avec `commit`."""
    active = await state.active()
    current = {p.key: p for p in problems}
    outcome = Outcome()
    stamp = now.isoformat()
    for key, problem in current.items():
        seen = active.get(key)
        if seen is None:
            outcome.new.append(problem)
            outcome.saves[key] = {"first": stamp, "sent": stamp, "message": problem.message}
        elif now - datetime.fromisoformat(seen["sent"]) >= repeat:
            outcome.repeated.append(problem)
            outcome.saves[key] = {**seen, "sent": stamp, "message": problem.message}
    for key, seen in active.items():
        if key not in current:
            outcome.resolved.append(seen.get("message", key))
            outcome.drops.append(key)
    return outcome


async def commit(state: AlertState, outcome: Outcome) -> None:
    """Enregistre l'alerte comme envoyée (à n'appeler que si une voie a abouti)."""
    for key, value in outcome.saves.items():
        await state.save(key, value)
    for key in outcome.drops:
        await state.drop(key)


def compose(outcome: Outcome, now: datetime) -> tuple[str, str]:
    """Objet et texte d'une alerte (une seule par passage, toutes voies confondues)."""
    ongoing = len(outcome.new) + len(outcome.repeated)
    subject = (
        f"StatPulse : {ongoing} alerte(s) d'exploitation"
        if ongoing
        else "StatPulse : problème(s) résolu(s)"
    )
    parts = [f"Surveillance StatPulse, {_when(now)}"]
    for title, lines in (
        ("Nouveau", [p.message for p in outcome.new]),
        ("Toujours en cours", [p.message for p in outcome.repeated]),
        ("Résolu", outcome.resolved),
    ):
        if lines:
            parts.append(f"{title} :\n" + "\n".join(f"- {line}" for line in lines))
    return subject, "\n\n".join(parts)


async def notify(
    settings: Settings,
    subject: str,
    body: str,
    *,
    mailer: Mailer | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[str]:
    """Envoie l'alerte par chaque voie configurée ; renvoie celles qui ont abouti (une voie en
    panne n'empêche pas l'autre)."""
    log.warning("%s\n%s", subject, body)  # aussi dans les logs du conteneur (aucune donnée perso)
    channels: list[str] = []
    smtp = SmtpMailer(settings)
    if settings.alert_email_to and (mailer is not None or smtp.configured):
        email = Email(to=settings.alert_email_to, subject=subject, text=body)
        try:
            if mailer is not None:
                await mailer.send(email)
            else:
                await smtp.send(email, strict=True)
            channels.append("email")
        except ProviderError as exc:
            log.error("alerte e-mail non envoyée : %s", exc)
    token = settings.telegram_bot_token
    if token is not None and settings.telegram_chat_id:
        client = TelegramClient(
            token.get_secret_value(), settings.telegram_chat_id, transport=transport
        )
        try:
            await client.send(f"{subject}\n\n{body}")
            channels.append("telegram")
        except ProviderError as exc:
            log.error("alerte Telegram non envoyée : %s", exc)
        finally:
            await client.aclose()
    if not channels:
        log.error("alerte non envoyée : aucune voie n'a abouti (ALERT_EMAIL_TO, TELEGRAM_*)")
    return channels


# --------------------------------------------------------------------------- passage complet


async def run(
    sessions: Sessions,
    settings: Settings,
    state: AlertState,
    *,
    now: datetime | None = None,
    disk_usage: Callable[[str], Any] = shutil.disk_usage,
    mailer: Mailer | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Un passage : contrôles, alertes (nouvelles, rappels, résolues), battement de cœur."""
    now = now or clock.real_now()
    publication = bool(settings.ledger_publish_repo.strip() and settings.ledger_publish_token)
    publication = publication and settings.server_role != "demo"  # jamais publié en démo
    problems: list[Problem] = []
    async with sessions() as session:
        if settings.statpulse_beat_enabled:
            # le délai de grâce des tâches jamais exécutées part du premier passage AVEC les
            # tâches planifiées, pas de la mise en service du serveur
            since = await state.since(now)
            # tâches désactivées par la configuration : elles s'arrêtent sans laisser d'exécution
            disabled = {
                name
                for name, active in (
                    ("publish_hashes", publication),
                    ("weekly_retrain", settings.statpulse_retrain_enabled),
                )
                if not active
            }
            problems += await check_jobs(session, now, since, disabled=frozenset(disabled))
            problems += await check_details(session, now)
        problems += await check_ledger(session, now, publication=publication)
    problems += await check_quota(sessions, settings, now)
    problems += check_disk(settings, disk_usage)
    outcome = await evaluate(problems, state, now, timedelta(hours=settings.alert_repeat_hours))
    channels: list[str] = []
    if outcome.any:
        subject, body = compose(outcome, now)
        channels = await notify(settings, subject, body, mailer=mailer, transport=transport)
        if channels:  # sinon, l'alerte repart au passage suivant
            await commit(state, outcome)
    heartbeat = None
    if settings.monitor_heartbeat_url is not None:
        heartbeat = await ping(
            settings.monitor_heartbeat_url.get_secret_value(),
            message=f"{len(problems)} problème(s) en cours",
            transport=transport,
        )
    return {
        "problems": sorted(p.key for p in problems),
        "new": len(outcome.new),
        "repeated": len(outcome.repeated),
        "resolved": len(outcome.resolved),
        "channels": channels,
        "heartbeat": heartbeat,
    }


# --------------------------------------------------------------------------- essai des voies


def main(
    argv: list[str] | None = None, *, transport: httpx.AsyncBaseTransport | None = None
) -> int:
    """Alerte d'essai sur chaque voie configurée, à lancer sur le serveur une fois .env rempli :
    `server/compose.sh exec worker python -m statpulse_worker.watchdog --test`."""
    parser = argparse.ArgumentParser(
        prog="python -m statpulse_worker.watchdog",
        description="Surveillance d'exploitation StatPulse (docs/adr/0015).",
    )
    parser.add_argument(
        "--test", action="store_true", help="envoie une alerte d'essai (e-mail, Telegram)"
    )
    args = parser.parse_args(argv)
    if not args.test:
        parser.print_help()
        return 2
    now = clock.real_now()
    channels = asyncio.run(
        notify(
            get_settings(),
            "StatPulse : alerte d'essai",
            f"Surveillance StatPulse, {_when(now)}\n\n"
            "Message d'essai : les alertes d'exploitation arrivent bien par cette voie.",
            transport=transport,
        )
    )
    print(f"Voies qui ont abouti : {', '.join(channels) or 'aucune'}")
    return 0 if channels else 1


if __name__ == "__main__":
    raise SystemExit(main())
