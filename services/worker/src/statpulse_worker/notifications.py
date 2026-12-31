"""Notifications Expo Push préparées et envoyées par le worker (ADR 0011).

Deux sortes :
- `followed_update` : l'analyse d'un match suivi a été recalculée avant le coup d'envoi (ligne
  `supersede` du journal) ; expire au coup d'envoi ;
- `new_predictions` : les analyses d'un jour de matchs ont paru (lignes `publish`), une seule
  notification par compte et par jour de matchs ; expire au premier coup d'envoi de ce jour.

Le serveur applique les réglages du compte :
- préférences (sans ligne : matchs suivis oui, nouveaux pronostics non) ;
- pause de jeu responsable (heure réelle : c'est une décision de la vraie vie) : rien n'est
  envoyé, la notification est sautée ;
- plafond par 24 h glissantes (heure réelle, comme la pause) : au-delà, sautée ;
- jamais la nuit (22 h – 8 h) dans le fuseau de l'appareil : la notification attend le matin
  et expire si le moment est passé.

Le contenu ne contient aucune probabilité (rien de VIP ne sort par une notification) ni aucun
mot de pari. En démo, l'heure est simulée et le titre commence par « Démo ».
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, func, select, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from statpulse_core import clock
from statpulse_core.models import (
    Device,
    Fixture,
    FollowedFixture,
    LedgerEntry,
    Notification,
    NotificationPreference,
    Prediction,
    ResponsibleGaming,
    Team,
)
from statpulse_core.models.notifications import DEFAULT_DAILY_CAP
from statpulse_engine import ledger
from statpulse_providers.expo_push import BATCH, ExpoPushClient, PushMessage

log = logging.getLogger("statpulse.worker.notifications")
Sessions = async_sessionmaker[AsyncSession]
LOOKBACK = timedelta(hours=6)  # lignes du journal prises en compte (relances sans trou)
CAP_WINDOW = timedelta(hours=24)
NIGHT_START, NIGHT_END = time(22), time(8)
BATCH_ROWS = 1000  # notifications examinées par page
MAX_PAGES = 20
INSERT_CHUNK = 1000

TEXTS: dict[str, dict[str, tuple[str, str]]] = {
    "fr": {
        "followed_update": (
            "Analyse mise à jour",
            "{home} – {away} : l'analyse a été recalculée avant le coup d'envoi.",
        ),
        "new_predictions": (
            "Nouvelles analyses",
            "{count} {matches} analysé{plural} pour le {day}. Probabilités estimées, "
            "sans garantie.",
        ),
    },
    "en": {
        "followed_update": (
            "Analysis updated",
            "{home} – {away}: the analysis was recalculated before kick-off.",
        ),
        "new_predictions": (
            "New analyses",
            "{count} {matches} analysed for {day}. Estimated probabilities, no guarantee.",
        ),
    },
}
DEMO_PREFIX = {"fr": "Démo · ", "en": "Demo · "}


def is_night(now: datetime, zone: str) -> bool:
    local = now.astimezone(ZoneInfo(zone)).time()
    return local >= NIGHT_START or local < NIGHT_END


def render(
    kind: str, params: dict[str, Any], locale: str, mode: str, zone: str = "UTC"
) -> tuple[str, str]:
    lang = locale if locale in TEXTS else "en"
    title, body = TEXTS[lang][kind]
    values = dict(params)
    if kind == "new_predictions":
        count = int(params["count"])
        # jour du premier match, dans le fuseau de l'appareil (00:30 à Paris = le lendemain)
        first = params.get("first_kickoff")
        day = (
            datetime.fromisoformat(first).astimezone(ZoneInfo(zone)).date()
            if first
            else date.fromisoformat(params["day"])
        )
        values["day"] = day.strftime("%d/%m") if lang == "fr" else day.strftime("%b %d")
        if lang == "fr":
            values.update(
                matches="match" if count == 1 else "matchs", plural="" if count == 1 else "s"
            )
        else:
            values["matches"] = "match" if count == 1 else "matches"
    if mode == "demo":
        title = DEMO_PREFIX[lang] + title
    return title, body.format(**values)


# --------------------------------------------------------------------------- préparation


async def prepare(session: AsyncSession, now: datetime, mode: str) -> int:
    """Crée les notifications dues d'après le journal récent ; sans doublon (clé unique)."""
    home, away = aliased(Team), aliased(Team)
    recent = and_(LedgerEntry.created_at > now - LOOKBACK, LedgerEntry.created_at <= now)
    rows: list[dict[str, Any]] = []

    followed = await session.execute(
        select(
            LedgerEntry.seq,
            Fixture.id,
            Fixture.kickoff_at,
            home.name,
            away.name,
            FollowedFixture.user_id,
        )
        .join(Prediction, Prediction.id == LedgerEntry.prediction_id)
        .join(Fixture, Fixture.id == Prediction.fixture_id)
        .join(home, home.id == Fixture.home_team_id)
        .join(away, away.id == Fixture.away_team_id)
        .join(FollowedFixture, FollowedFixture.fixture_id == Fixture.id)
        .outerjoin(
            NotificationPreference, NotificationPreference.user_id == FollowedFixture.user_id
        )
        .where(
            recent,
            LedgerEntry.entry_type == "supersede",
            Fixture.kickoff_at > now,
            func.coalesce(NotificationPreference.followed_updates, true()),
        )
    )
    for seq, fixture_id, kickoff, home_name, away_name, user_id in followed:
        rows.append(
            _row(
                user_id,
                mode,
                "followed_update",
                f"update:{seq}",
                fixture_id,
                {"home": home_name, "away": away_name},
                now,
                kickoff,
            )
        )

    days = await session.execute(
        select(Fixture.id, Fixture.kickoff_at)
        .join(Prediction, Prediction.fixture_id == Fixture.id)
        .join(LedgerEntry, LedgerEntry.prediction_id == Prediction.id)
        .where(recent, LedgerEntry.entry_type == "publish", Fixture.kickoff_at > now)
    )
    by_day: dict[date, dict[int, datetime]] = defaultdict(dict)
    for fixture_id, kickoff in days:
        by_day[kickoff.date()][fixture_id] = kickoff  # un match publié en retard compte une fois
    if by_day:
        subscribers = list(
            (
                await session.execute(
                    select(NotificationPreference.user_id).where(
                        NotificationPreference.new_predictions
                    )
                )
            ).scalars()
        )
        for day, kickoffs in by_day.items():
            for user_id in subscribers:
                rows.append(
                    _row(
                        user_id,
                        mode,
                        "new_predictions",
                        f"new:{day.isoformat()}",
                        None,
                        {
                            "count": len(kickoffs),
                            "day": day.isoformat(),
                            "first_kickoff": min(kickoffs.values()).isoformat(),
                        },
                        now,
                        min(kickoffs.values()),
                    )
                )
    created = 0
    for start in range(0, len(rows), INSERT_CHUNK):  # limite de paramètres d'asyncpg
        result = await session.execute(
            insert(Notification)
            .values(rows[start : start + INSERT_CHUNK])
            .on_conflict_do_nothing(constraint="uq_notifications_dedupe")
        )
        created += int(result.rowcount or 0)  # type: ignore[attr-defined]
    return created


def _row(
    user_id: uuid.UUID,
    mode: str,
    kind: str,
    key: str,
    fixture_id: int | None,
    params: dict[str, Any],
    now: datetime,
    expires: datetime,
) -> dict[str, Any]:
    return {
        "user_id": user_id,
        "mode": mode,
        "kind": kind,
        "dedupe_key": key,
        "fixture_id": fixture_id,
        "params": params,
        "status": "pending",
        "created_at": now,
        "expires_at": expires,
    }


# --------------------------------------------------------------------------- envoi


@dataclass
class Planned:
    """Notification à envoyer : ses messages (un par appareil éveillé)."""

    notification_id: int
    messages: list[PushMessage]


@dataclass
class Plan:
    to_send: list[Planned] = field(default_factory=list)
    statuses: dict[int, str] = field(default_factory=dict)  # pause, plafond, sans appareil


async def _sent_last_24h(
    session: AsyncSession, users: set[uuid.UUID], real: datetime
) -> dict[uuid.UUID, int]:
    """Envois des dernières 24 h réelles, tous modes confondus : le téléphone, lui, est réel."""
    rows = await session.execute(
        select(Notification.user_id, func.count())
        .where(
            Notification.user_id.in_(users),
            Notification.status == "sent",
            Notification.sent_real_at > real - CAP_WINDOW,
        )
        .group_by(Notification.user_id)
    )
    return {user_id: int(count) for user_id, count in rows.all()}


async def plan(session: AsyncSession, now: datetime, mode: str) -> Plan:
    """Décide pour chaque notification en attente : envoi, saut motivé ou attente du matin.

    Pause, plafond et nuit suivent l'heure du système (décisions et téléphones de la vraie vie,
    pause écrite par l'API), même sous l'horloge pilotée de la répétition ; l'expiration suit
    l'horloge du mode (coup d'envoi simulé en démo).
    """
    real = clock.wall_now()
    result = Plan()
    sent: dict[uuid.UUID, int] = {}
    last_id = 0
    for _ in range(MAX_PAGES):  # pagination : les « nuit » ne bloquent pas la file
        page = list(
            (
                await session.execute(
                    select(Notification)
                    .where(
                        Notification.mode == mode,
                        Notification.status == "pending",
                        Notification.expires_at > now,
                        Notification.id > last_id,
                    )
                    .order_by(Notification.id)
                    .limit(BATCH_ROWS)
                )
            ).scalars()
        )
        if not page:
            break
        last_id = page[-1].id
        users = {n.user_id for n in page}
        settings = {
            r.user_id: r
            for r in (
                await session.execute(
                    select(ResponsibleGaming).where(ResponsibleGaming.user_id.in_(users))
                )
            ).scalars()
        }
        devices: dict[uuid.UUID, list[Device]] = defaultdict(list)
        for device in (
            await session.execute(select(Device).where(Device.user_id.in_(users)))
        ).scalars():
            devices[device.user_id].append(device)
        missing = users - sent.keys()
        if missing:
            counted = await _sent_last_24h(session, missing, real)
            sent.update({u: counted.get(u, 0) for u in missing})
        for n in page:
            rg = settings.get(n.user_id)
            if rg is not None and rg.paused_until is not None and rg.paused_until > real:
                result.statuses[n.id] = "skipped_pause"
                continue
            cap = rg.daily_notification_cap if rg is not None else DEFAULT_DAILY_CAP
            if sent[n.user_id] >= cap:
                result.statuses[n.id] = "skipped_cap"
                continue
            targets = devices.get(n.user_id, [])
            if not targets:
                result.statuses[n.id] = "skipped_no_device"
                continue
            awake = [d for d in targets if not is_night(real, d.timezone)]
            if not awake:
                continue  # la nuit partout (heure réelle) : attend le matin, ou expire
            sent[n.user_id] += 1
            messages = []
            for device in awake:
                title, body = render(n.kind, n.params, device.locale, mode, device.timezone)
                data: dict[str, Any] = {"kind": n.kind, "mode": mode}
                if n.fixture_id is not None:
                    data["fixture_id"] = n.fixture_id
                messages.append(PushMessage(device.expo_token, title, body, data))
            result.to_send.append(Planned(n.id, messages))
        if len(page) < BATCH_ROWS:
            break
    return result


def _batches(planned: list[Planned]) -> list[list[Planned]]:
    """Lots d'au plus `BATCH` messages, sans couper une notification en deux."""
    batches: list[list[Planned]] = []
    current: list[Planned] = []
    size = 0
    for item in planned:
        if current and size + len(item.messages) > BATCH:
            batches.append(current)
            current, size = [], 0
        current.append(item)
        size += len(item.messages)
    if current:
        batches.append(current)
    return batches


async def run(
    sessions: Sessions, client: ExpoPushClient, *, now: datetime | None = None
) -> dict[str, Any]:
    """Prépare puis envoie lot par lot ; chaque lot envoyé est enregistré aussitôt.

    Un échec d'Expo arrête la tâche (`ProviderError`) : les lots déjà partis sont enregistrés
    (jamais renvoyés), les suivants restent en attente pour la relance.
    """
    now = now or clock.now()
    async with sessions() as session, session.begin():
        mode = await ledger.chain_mode(session)
        expired = await session.execute(
            update(Notification)
            .where(
                Notification.mode == mode,
                Notification.status == "pending",
                Notification.expires_at <= now,
            )
            .values(status="expired")
        )
        created = await prepare(session, now, mode)
        todo = await plan(session, now, mode)
        counts: dict[str, int] = defaultdict(int)
        for notification_id, status in todo.statuses.items():
            await session.execute(
                update(Notification).where(Notification.id == notification_id).values(status=status)
            )
            counts[status] += 1
    removed = 0
    messages = 0
    for batch in _batches(todo.to_send):
        flat = [m for item in batch for m in item.messages]
        tickets = await client.send(flat)
        messages += len(flat)
        async with sessions() as session, session.begin():
            cursor = 0
            gone: list[str] = []
            for item in batch:
                mine = tickets[cursor : cursor + len(item.messages)]  # tickets dans l'ordre
                cursor += len(item.messages)
                delivered = any(t.ok for t in mine)
                error = None if delivered else next((t.error for t in mine if t.error), None)
                gone += [t.token for t in mine if t.device_gone]
                await session.execute(
                    update(Notification)
                    .where(Notification.id == item.notification_id)
                    .values(
                        status="sent" if delivered else "failed",
                        sent_at=now if delivered else None,
                        sent_real_at=clock.wall_now() if delivered else None,
                        error=error,
                    )
                )
                counts["sent" if delivered else "failed"] += 1
            if gone:
                await session.execute(delete(Device).where(Device.expo_token.in_(gone)))
                removed += len(set(gone))
    if removed:
        log.info("%d appareil(s) oublié(s) : jeton Expo révoqué", removed)
    return {
        "mode": mode,
        "created": created,
        "expired": int(expired.rowcount or 0),  # type: ignore[attr-defined]
        "messages": messages,
        "devices_removed": removed,
        **counts,
    }
