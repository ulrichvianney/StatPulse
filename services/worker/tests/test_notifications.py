"""Notifications (ADR 0011) : préférences, pause, plafond, nuit, doublons, jetons révoqués ;
rattrapage au démarrage du worker. Jeu synthétique, Expo simulé (aucun envoi réel)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from engine_db_support import finish_fixtures, load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core import clock
from statpulse_core.models import (
    Device,
    FollowedFixture,
    JobRun,
    LedgerEntry,
    Notification,
    NotificationPreference,
    Prediction,
    ResponsibleGaming,
    User,
)
from statpulse_core.settings import Settings
from statpulse_engine import ledger
from statpulse_providers.expo_push import ExpoPushClient, PushMessage
from statpulse_worker import notifications, scheduled
from statpulse_worker.tasks import should_catch_up

DAY = datetime(2024, 11, 9, tzinfo=UTC)  # samedi : matchs synthétiques à 15, 17 et 19 h
EVENING = DAY - timedelta(hours=6)  # vendredi 18:00 UTC (19:00 à Paris, 03:00 à Tokyo)
FORBIDDEN = ("gagn", "pari", "bookmaker", "cote", "%")


def _token(name: str) -> str:
    return f"ExponentPushToken[{name:0<12}]"


class FakeExpo:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        batch = json.loads(request.content)
        self.sent += batch
        tickets = [
            {"status": "error", "details": {"error": "DeviceNotRegistered"}}
            if "gone" in m["to"]
            else {"status": "ok", "id": uuid.uuid4().hex}
            for m in batch
        ]
        return httpx.Response(200, json={"data": tickets})


async def _user(
    session: AsyncSession,
    name: str,
    *,
    zone: str | None = "Europe/Paris",
    new_predictions: bool = True,
    paused: bool = False,
) -> uuid.UUID:
    user = User(email=f"{name}@example.com", country="FR", adult_confirmed_at=datetime.now(UTC))
    session.add(user)
    await session.flush()
    if zone is not None:
        session.add(
            Device(
                user_id=user.id,
                expo_token=_token(name),
                platform="android",
                locale="fr",
                timezone=zone,
            )
        )
    session.add(NotificationPreference(user_id=user.id, new_predictions=new_predictions))
    if paused:
        session.add(
            ResponsibleGaming(
                user_id=user.id,
                daily_notification_cap=3,
                paused_until=datetime.now(UTC) + timedelta(days=3),
            )
        )
    return user.id


async def _statuses(engine: AsyncEngine) -> dict[tuple[str, str], str]:
    async with AsyncSession(engine) as session:
        rows = await session.execute(
            select(User.email, Notification.dedupe_key, Notification.status).join(
                User, User.id == Notification.user_id
            )
        )
        return {(str(email).split("@")[0], key): status for email, key, status in rows.all()}


async def _supersede(engine: AsyncEngine, fixture_id: int, at: datetime) -> None:
    async with AsyncSession(engine) as session, session.begin():
        entry, prediction = (
            await session.execute(
                select(LedgerEntry, Prediction)
                .join(Prediction, Prediction.id == LedgerEntry.prediction_id)
                .where(Prediction.fixture_id == fixture_id)
                .order_by(LedgerEntry.seq.desc())
                .limit(1)
            )
        ).one()
        await ledger.append_supersede(
            session, entry.seq, prediction, {"fixture_id": fixture_id}, "recalcul H-45", now=at
        )


def test_texts_never_talk_about_betting_and_mark_the_demo() -> None:
    for lang in ("fr", "en"):
        for kind, params in (
            ("followed_update", {"home": "A", "away": "B"}),
            ("new_predictions", {"count": 2, "day": "2024-11-09"}),
        ):
            for mode in ("normal", "demo"):
                title, body = notifications.render(kind, params, lang, mode)
                text = f"{title} {body}".lower()
                assert not any(word in text for word in FORBIDDEN), text
                assert title.startswith(("Démo", "Demo")) == (mode == "demo")
    assert notifications.render(
        "new_predictions", {"count": 1, "day": "2024-11-09"}, "fr", "normal"
    )[1].startswith("1 match analysé pour le 09/11")
    assert notifications.is_night(EVENING, "Asia/Tokyo")
    assert not notifications.is_night(EVENING, "Europe/Paris")


async def test_server_applies_preferences_pause_cap_and_night(
    migrated: tuple[AsyncEngine, str], synth: Synthetic, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref, before=DAY)
        await load_fixtures(
            session, synth, ref, after=DAY, before=DAY + timedelta(days=1), unplayed=True
        )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    assert (await scheduled.day_before(sessions, now=EVENING))["published"] > 0
    async with AsyncSession(engine) as session, session.begin():
        alice = await _user(session, "alice", new_predictions=True)
        await _user(session, "tokyo", zone="Asia/Tokyo")
        await _user(session, "paused", paused=True)
        await _user(session, "nodevice", zone=None)
        await _user(session, "gone")
        await _user(session, "quiet", new_predictions=False)
        followed = (
            await session.execute(
                select(Prediction.fixture_id).order_by(Prediction.fixture_id).limit(1)
            )
        ).scalar_one()
        session.add(FollowedFixture(user_id=alice, fixture_id=followed))

    expo = FakeExpo()
    client = ExpoPushClient(transport=httpx.MockTransport(expo.handler))
    assert await scheduled.send_notifications(sessions, None) == {"status": "disabled"}

    async def send(at: datetime) -> dict[str, Any]:
        # nuit et plafond suivent l'heure du système : figée ici à l'heure du passage
        monkeypatch.setattr(clock, "wall_now", lambda: at)
        return await scheduled.send_notifications(sessions, client, now=at)

    first = await send(EVENING + timedelta(minutes=5))
    key = f"new:{DAY.date().isoformat()}"
    status = await _statuses(engine)
    assert status[("alice", key)] == "sent"
    assert status[("tokyo", key)] == "pending"  # 03:00 à Tokyo : attend le matin
    assert status[("paused", key)] == "skipped_pause"
    assert status[("nodevice", key)] == "skipped_no_device"
    assert status[("gone", key)] == "failed"
    assert ("quiet", key) not in status
    assert first["devices_removed"] == 1
    assert [m["to"] for m in expo.sent] == [_token("alice"), _token("gone")]
    assert (
        expo.sent[0]["title"] == "Nouvelles analyses" and expo.sent[0]["data"]["mode"] == "normal"
    )

    again = await send(EVENING + timedelta(minutes=10))
    assert again["created"] == 0 and again["messages"] == 0  # aucune relance en double

    # recalcul H-45 d'un match suivi : alerte « Analyse mise à jour », sans probabilité
    await _supersede(engine, followed, EVENING + timedelta(hours=1))
    await send(EVENING + timedelta(hours=1, minutes=5))
    update = expo.sent[-1]
    assert update["to"] == _token("alice") and update["title"] == "Analyse mise à jour"
    assert update["data"]["fixture_id"] == followed

    # plafond : 2 envoyés en 24 h, plafond abaissé à 2 -> le recalcul suivant est sauté
    async with AsyncSession(engine) as session, session.begin():
        session.add(ResponsibleGaming(user_id=alice, daily_notification_cap=2))
    await _supersede(engine, followed, EVENING + timedelta(hours=2))
    await send(EVENING + timedelta(hours=2, minutes=5))
    skipped = [
        s
        for (user, k), s in (await _statuses(engine)).items()
        if user == "alice" and k.startswith("update:")
    ]
    assert sorted(skipped) == ["sent", "skipped_cap"]

    # Tokyo : 09:00 locales, avant le premier coup d'envoi -> envoyée
    await send(DAY + timedelta(minutes=30))
    assert (await _statuses(engine))[("tokyo", key)] == "sent"
    await client.aclose()


async def test_catch_up_settles_and_seals_what_was_missed(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref, before=DAY)
        await load_fixtures(
            session, synth, ref, after=DAY, before=DAY + timedelta(days=1), unplayed=True
        )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    await scheduled.day_before(sessions, now=EVENING)
    async with AsyncSession(engine) as session, session.begin():
        await finish_fixtures(session, synth, ref, DAY, DAY + timedelta(days=1))
    # worker arrêté pendant la nuit : au redémarrage, tout ce qui est dû est rattrapé
    restart = DAY + timedelta(days=1, hours=9)
    done = await scheduled.catch_up(sessions, None, now=restart)
    assert done["settle"]["settled"] > 0 and done["seal"]["sealed"] >= 1
    assert done["last_success"] == {"settle": None, "seal": None}
    again = await scheduled.catch_up(sessions, None, now=restart)
    assert again["settle"]["settled"] == 0 and again["seal"]["sealed"] == 0
    assert again["last_success"]["settle"] is not None
    async with AsyncSession(engine) as session:
        runs = list(
            (
                await session.execute(select(JobRun.status).where(JobRun.job_name == "catch_up"))
            ).scalars()
        )
    assert runs == ["success", "success"]


def test_catch_up_runs_only_for_the_production_beat() -> None:
    def make(**values: Any) -> Settings:
        return Settings(_env_file=None, database_url=None, **values)  # type: ignore[call-arg]

    assert not should_catch_up(make())
    assert should_catch_up(make(statpulse_beat_enabled=True))
    assert not should_catch_up(make(statpulse_beat_enabled=True, statpulse_mode="demo"))


def test_batches_never_split_a_notification() -> None:
    def item(i: int, n: int) -> notifications.Planned:
        msgs = [PushMessage(_token(f"t{i}d{j}"), "t", "b") for j in range(n)]
        return notifications.Planned(i, msgs)

    planned = [item(i, 3) for i in range(70)]  # 210 messages
    batches = notifications._batches(planned)
    assert [sum(len(p.messages) for p in b) for b in batches] == [99, 99, 12]
    assert [p.notification_id for b in batches for p in b] == list(range(70))


def test_new_predictions_day_is_shown_in_the_device_zone() -> None:
    params = {"count": 1, "day": "2024-11-09", "first_kickoff": "2024-11-09T23:30:00+00:00"}
    assert (
        "pour le 10/11"
        in notifications.render("new_predictions", params, "fr", "normal", "Europe/Paris")[1]
    )
    assert (
        "pour le 09/11" in notifications.render("new_predictions", params, "fr", "normal", "UTC")[1]
    )
