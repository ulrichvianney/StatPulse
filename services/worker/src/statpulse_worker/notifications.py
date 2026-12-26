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
- plafond par 24 h glissantes (horloge du mode) : au-delà, sautée ;
- jamais la nuit (22 h – 8 h) dans le fuseau de l'appareil : la notification attend le matin
  et expire si le moment est passé.

Le contenu ne contient aucune probabilité (rien de VIP ne sort par une notification) ni aucun
mot de pari. En démo, l'heure est simulée et le titre commence par « Démo ».
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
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
from statpulse_providers.expo_push import ExpoPushClient, PushMessage

log = logging.getLogger("statpulse.worker.notifications")
Sessions = async_sessionmaker[AsyncSession]
LOOKBACK = timedelta(hours=6)  # lignes du journal prises en compte (relances sans trou)
CAP_WINDOW = timedelta(hours=24)
NIGHT_START, NIGHT_END = time(22), time(8)
BATCH_ROWS = 1000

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


def render(kind: str, params: dict[str, Any], locale: str, mode: str) -> tuple[str, str]:
    lang = locale if locale in TEXTS else "en"
    title, body = TEXTS[lang][kind]
    values = dict(params)
    if kind == "new_predictions":
        count = int(params["count"])
        day = date.fromisoformat(params["day"])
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
        select(Fixture.kickoff_at)
        .join(Prediction, Prediction.fixture_id == Fixture.id)
        .join(LedgerEntry, LedgerEntry.prediction_id == Prediction.id)
        .where(recent, LedgerEntry.entry_type == "publish", Fixture.kickoff_at > now)
    )
    by_day: dict[date, list[datetime]] = defaultdict(list)
    for (kickoff,) in days:
        by_day[kickoff.date()].append(kickoff)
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
                        {"count": len(kickoffs), "day": day.isoformat()},
                        now,
                        min(kickoffs),
                    )
                )
    if not rows:
        return 0
    result = await session.execute(
        insert(Notification)
        .values(rows)
        .on_conflict_do_nothing(constraint="uq_notifications_dedupe")
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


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
class Plan:
    messages: list[PushMessage]
    by_notification: dict[int, list[str]]  # id -> jetons visés
    statuses: dict[int, str]  # id -> statut final sans envoi (pause, plafond, sans appareil)


async def plan(session: AsyncSession, now: datetime, mode: str) -> Plan:
    pending = list(
        (
            await session.execute(
                select(Notification)
                .where(
                    Notification.mode == mode,
                    Notification.status == "pending",
                    Notification.expires_at > now,
                )
                .order_by(Notification.created_at, Notification.id)
                .limit(BATCH_ROWS)
            )
        ).scalars()
    )
    users = {n.user_id for n in pending}
    if not users:
        return Plan([], {}, {})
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
    sent: dict[uuid.UUID, int] = dict(
        (
            await session.execute(
                select(Notification.user_id, func.count())
                .where(
                    Notification.user_id.in_(users),
                    Notification.mode == mode,
                    Notification.status == "sent",
                    Notification.sent_at > now - CAP_WINDOW,
                )
                .group_by(Notification.user_id)
            )
        ).all()
    )
    real = clock.real_now()
    result = Plan([], {}, {})
    for n in pending:
        rg = settings.get(n.user_id)
        if rg is not None and rg.paused_until is not None and rg.paused_until > real:
            result.statuses[n.id] = "skipped_pause"
            continue
        cap = rg.daily_notification_cap if rg is not None else DEFAULT_DAILY_CAP
        if sent.get(n.user_id, 0) >= cap:
            result.statuses[n.id] = "skipped_cap"
            continue
        targets = devices.get(n.user_id, [])
        if not targets:
            result.statuses[n.id] = "skipped_no_device"
            continue
        awake = [d for d in targets if not is_night(now, d.timezone)]
        if not awake:
            continue  # la nuit partout : attend le matin (ou expire)
        sent[n.user_id] = sent.get(n.user_id, 0) + 1
        result.by_notification[n.id] = [d.expo_token for d in awake]
        for device in awake:
            title, body = render(n.kind, n.params, device.locale, mode)
            data: dict[str, Any] = {"kind": n.kind, "mode": mode}
            if n.fixture_id is not None:
                data["fixture_id"] = n.fixture_id
            result.messages.append(PushMessage(device.expo_token, title, body, data))
    return result


async def run(
    sessions: Sessions, client: ExpoPushClient, *, now: datetime | None = None
) -> dict[str, Any]:
    """Prépare puis envoie ; un échec d'Expo laisse les notifications en attente (relance)."""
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
    tickets = await client.send(todo.messages) if todo.messages else []
    ok_tokens = {t.token for t in tickets if t.ok}
    errors = {t.token: t.error for t in tickets if not t.ok}
    gone = [t.token for t in tickets if t.device_gone]
    counts: dict[str, int] = defaultdict(int)
    async with sessions() as session, session.begin():
        for notification_id, status in todo.statuses.items():
            await session.execute(
                update(Notification).where(Notification.id == notification_id).values(status=status)
            )
            counts[status] += 1
        for notification_id, tokens in todo.by_notification.items():
            delivered = any(t in ok_tokens for t in tokens)
            error = None if delivered else next((errors[t] for t in tokens if t in errors), None)
            await session.execute(
                update(Notification)
                .where(Notification.id == notification_id)
                .values(
                    status="sent" if delivered else "failed",
                    sent_at=now if delivered else None,
                    error=error,
                )
            )
            counts["sent" if delivered else "failed"] += 1
        if gone:
            await session.execute(delete(Device).where(Device.expo_token.in_(gone)))
    if gone:
        log.info("%d appareil(s) oublié(s) : jeton Expo révoqué", len(gone))
    return {
        "mode": mode,
        "created": created,
        "expired": int(expired.rowcount or 0),  # type: ignore[attr-defined]
        "messages": len(todo.messages),
        "devices_removed": len(gone),
        **counts,
    }
