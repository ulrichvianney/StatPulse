"""Surveillance d'exploitation (docs/adr/0015) : contrôles, alertes, rappels, battement de cœur.

Aucun envoi réel : faux expéditeur, transports HTTP simulés ; données synthétiques.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from engine_db_support import load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core.models import JobRun, LedgerPublication, ProviderQuota
from statpulse_core.settings import Settings
from statpulse_providers import ProviderError
from statpulse_providers.heartbeat import ping
from statpulse_providers.mailer import OutboxMailer
from statpulse_providers.telegram import TelegramClient
from statpulse_worker import scheduled, watchdog

NOW = datetime(2026, 12, 27, 9, 0, tzinfo=UTC)
TOKEN = "123456:secret-bot-token"


def _settings(**values: Any) -> Settings:
    return Settings(_env_file=None, database_url=None, **values)  # type: ignore[call-arg]


class Recorder:
    """Transport HTTP simulé : garde les requêtes, répond `status`."""

    def __init__(self, status: int = 200) -> None:
        self.requests: list[httpx.Request] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, json={"ok": self.status == 200})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


# --------------------------------------------------------------------------- sans base


async def test_alerts_are_sent_once_repeated_then_resolved() -> None:
    state = watchdog.MemoryAlertState()
    repeat = timedelta(hours=6)
    disk = watchdog.Problem("disk", "Disque : 85 % occupé (3,0 Go libres).")
    first = await watchdog.evaluate([disk], state, NOW, repeat)
    assert [p.key for p in first.new] == ["disk"] and first.any
    quiet = await watchdog.evaluate([disk], state, NOW + timedelta(minutes=5), repeat)
    assert not quiet.any  # pas de nouvel envoi avant le rappel
    reminder = await watchdog.evaluate([disk], state, NOW + timedelta(hours=6), repeat)
    assert [p.key for p in reminder.repeated] == ["disk"]
    resolved = await watchdog.evaluate([], state, NOW + timedelta(hours=7), repeat)
    assert resolved.resolved == [disk.message] and await state.active() == {}
    subject, body = watchdog.compose(resolved, NOW)
    assert subject == "StatPulse : problème(s) résolu(s)" and "Résolu :\n- Disque" in body


async def test_notify_uses_email_and_telegram_without_leaking_the_token() -> None:
    outbox = OutboxMailer()
    telegram = Recorder()
    settings = _settings(
        alert_email_to="ops@example.org", telegram_bot_token=TOKEN, telegram_chat_id="42"
    )
    channels = await watchdog.notify(
        settings, "StatPulse : 1 alerte(s)", "texte", mailer=outbox, transport=telegram.transport
    )
    assert channels == ["email", "telegram"]
    assert outbox.sent[0].to == "ops@example.org" and outbox.sent[0].text == "texte"
    [request] = telegram.requests
    assert request.url.path.endswith("/sendMessage")
    assert json.loads(request.content)["chat_id"] == "42"
    # erreur réseau : le message ne contient jamais l'URL, donc jamais le jeton
    client = TelegramClient(TOKEN, "42", transport=httpx.MockTransport(_raise))
    with pytest.raises(ProviderError) as exc:
        await client.send("x")
    await client.aclose()
    assert TOKEN not in str(exc.value) and exc.value.__cause__ is None
    # aucune voie configurée : rien n'est envoyé (journalisé)
    assert await watchdog.notify(_settings(), "s", "b") == []


def _raise(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(f"échec vers {request.url}")


async def test_heartbeat_success_failure_and_errors() -> None:
    hc = Recorder()
    assert await ping("https://hc.example/ping/abc", message="0 problème", transport=hc.transport)
    assert await ping("https://hc.example/ping/abc/", fail=True, transport=hc.transport)
    assert [r.url.path for r in hc.requests] == ["/ping/abc", "/ping/abc/fail"]
    assert not await ping("https://hc.example/ping/abc", transport=Recorder(500).transport)
    assert not await ping("https://hc.example/ping/abc", transport=httpx.MockTransport(_raise))


def test_disk_threshold() -> None:
    settings = _settings(alert_disk_threshold=0.8)
    assert watchdog.check_disk(settings, lambda _: (100, 79, 21)) == []
    [problem] = watchdog.check_disk(settings, lambda _: (100 * 10**9, 85 * 10**9, 15 * 10**9))
    assert problem.key == "disk" and problem.message == "Disque : 85 % occupé (15,0 Go libres)."

    def unreadable(_: str) -> Any:
        raise OSError("absent")

    assert watchdog.check_disk(settings, unreadable) == []


# --------------------------------------------------------------------------- avec base


async def test_failed_and_missing_jobs(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        session.add_all(
            [
                JobRun(job_name="seal", status="success", started_at=NOW - timedelta(days=1)),
                JobRun(
                    job_name="seal",
                    status="failed",
                    started_at=NOW - timedelta(hours=9),
                    error="TypeError: boom\ntrace",
                ),
                JobRun(
                    job_name="near_kickoff",
                    status="success",
                    started_at=NOW - timedelta(minutes=42),
                ),
                JobRun(job_name="settle", status="paused", started_at=NOW - timedelta(minutes=5)),
            ]
        )
    async with AsyncSession(engine) as session:
        recent = await watchdog.check_jobs(session, NOW, watching_since=NOW - timedelta(hours=1))
        installed = await watchdog.check_jobs(
            session, NOW, watching_since=NOW - timedelta(hours=30)
        )
    by_key = {p.key: p.message for p in recent}
    assert set(by_key) == {"job-failed:seal", "job-missing:near_kickoff"}
    assert by_key["job-failed:seal"] == (
        "Tâche « seal » en échec (2026-12-27 00:00 UTC) : TypeError: boom"
    )
    assert "depuis 42 min (attendue toutes les 5 min)" in by_key["job-missing:near_kickoff"]
    # surveillance active depuis 30 h : les tâches quotidiennes jamais vues sont signalées
    assert {p.key for p in installed} - set(by_key) == {
        "job-missing:night_sync",
        "job-missing:day_before",
        "job-missing:publish_hashes",
    }


async def test_unsealed_then_unpublished_days(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    day = datetime(2024, 11, 9, tzinfo=UTC)
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref, before=day)
        await load_fixtures(
            session, synth, ref, after=day, before=day + timedelta(days=1), unplayed=True
        )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    published = await scheduled.day_before(sessions, now=day - timedelta(hours=6))
    assert published["published"] > 0  # lignes au journal le 8 novembre
    async with AsyncSession(engine) as session:
        early = await watchdog.check_ledger(session, day + timedelta(minutes=30), publication=True)
        late = await watchdog.check_ledger(session, day + timedelta(hours=1), publication=True)
    assert early == []  # avant 00:45 UTC : le scellement peut encore passer
    assert [p.key for p in late] == ["unsealed:2024-11-08"]
    await scheduled.seal(sessions, now=day + timedelta(minutes=5))
    async with AsyncSession(engine) as session:
        sealed = await watchdog.check_ledger(session, day + timedelta(hours=2), publication=True)
        quiet = await watchdog.check_ledger(session, day + timedelta(hours=2), publication=False)
    assert [p.key for p in sealed] == ["unpublished:2024-11-08"] and quiet == []
    async with AsyncSession(engine) as session, session.begin():
        session.add(
            LedgerPublication(
                day=day.date() - timedelta(days=1), last_hash="h" * 64, path="p", url="u"
            )
        )
    async with AsyncSession(engine) as session:
        assert (
            await watchdog.check_ledger(session, day + timedelta(hours=2), publication=True) == []
        )


async def test_quota_threshold(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    settings = _settings(api_sports_plan="free")
    assert await watchdog.check_quota(sessions, settings, NOW) == []
    async with AsyncSession(engine) as session, session.begin():
        session.add(ProviderQuota(provider="api_sports", day=NOW.date(), calls_counted=83))
    [problem] = await watchdog.check_quota(sessions, settings, NOW)
    assert problem.key == "quota:2026-12-27"
    assert problem.message == "Quota API-Sports : 83 % utilisé aujourd'hui (83 requêtes sur 100)."


async def test_full_pass_alerts_and_beats(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    outbox = OutboxMailer()
    http = Recorder()
    settings = _settings(
        alert_email_to="ops@example.org",
        monitor_heartbeat_url="https://hc.example/ping/abc",
        alert_disk_threshold=0.8,
    )
    state = watchdog.MemoryAlertState()
    full = lambda _: (100, 90, 10)  # noqa: E731
    result = await watchdog.run(
        sessions, settings, state, now=NOW, disk_usage=full, mailer=outbox, transport=http.transport
    )
    assert result["problems"] == ["disk"] and result["new"] == 1
    assert result["channels"] == ["email"] and result["heartbeat"] is True
    assert outbox.sent[0].subject == "StatPulse : 1 alerte(s) d'exploitation"
    # passage suivant : même problème, ni nouvel e-mail ni rappel ; le battement continue
    again = await watchdog.run(
        sessions,
        settings,
        state,
        now=NOW + timedelta(minutes=5),
        disk_usage=full,
        mailer=outbox,
        transport=http.transport,
    )
    assert again["new"] == 0 and len(outbox.sent) == 1 and len(http.requests) == 2
