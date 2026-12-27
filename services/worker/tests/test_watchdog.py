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
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core.models import (
    Competition,
    Fixture,
    JobRun,
    LedgerPublication,
    ProviderQuota,
    Season,
    Team,
    TeamMatchStat,
)
from statpulse_core.settings import Settings
from statpulse_providers import ProviderError
from statpulse_providers.heartbeat import ping
from statpulse_providers.mailer import Email, OutboxMailer, SmtpMailer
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

    async def sent(problems: list[watchdog.Problem], at: datetime) -> watchdog.Outcome:
        outcome = await watchdog.evaluate(problems, state, at, repeat)
        await watchdog.commit(state, outcome)  # comme après un envoi réussi
        return outcome

    unsent = await watchdog.evaluate([disk], state, NOW, repeat)
    assert [p.key for p in unsent.new] == ["disk"] and await state.active() == {}
    first = await sent([disk], NOW)
    assert [p.key for p in first.new] == ["disk"] and first.any
    quiet = await sent([disk], NOW + timedelta(minutes=5))
    assert not quiet.any  # pas de nouvel envoi avant le rappel
    reminder = await sent([disk], NOW + timedelta(hours=6))
    assert [p.key for p in reminder.repeated] == ["disk"]
    resolved = await sent([], NOW + timedelta(hours=7))
    assert resolved.resolved == [disk.message] and await state.active() == {}
    subject, body = watchdog.compose(resolved, NOW)
    assert subject == "StatPulse : problème(s) résolu(s)" and "Résolu :\n- Disque" in body


class BrokenMailer:
    """Faux expéditeur en panne (SMTP injoignable)."""

    async def send(self, email: Email) -> None:
        raise ProviderError("échec d'envoi d'e-mail : SMTPServerDisconnected")


async def test_one_broken_channel_does_not_block_the_other() -> None:
    settings = _settings(
        alert_email_to="ops@example.org", telegram_bot_token=TOKEN, telegram_chat_id="42"
    )
    telegram = Recorder()
    channels = await watchdog.notify(
        settings, "s", "b", mailer=BrokenMailer(), transport=telegram.transport
    )
    assert channels == ["telegram"] and len(telegram.requests) == 1
    down = Recorder(500).transport
    assert await watchdog.notify(settings, "s", "b", mailer=BrokenMailer(), transport=down) == []


async def test_strict_smtp_errors_are_raised_without_the_address() -> None:
    email = Email(to="ops@example.org", subject="s", text="b")
    with pytest.raises(ProviderError, match="SMTP non configuré"):
        await SmtpMailer(_settings()).send(email, strict=True)
    await SmtpMailer(_settings()).send(email)  # e-mails de l'app : journalisé, jamais levé
    closed = _settings(smtp_host="127.0.0.1", smtp_port=1, email_from="no-reply@example.org")
    with pytest.raises(ProviderError) as exc:
        await SmtpMailer(closed).send(email, strict=True)
    assert "ops@example.org" not in str(exc.value) and exc.value.__cause__ is None


def test_test_command(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    telegram = Recorder()
    configured = _settings(telegram_bot_token=TOKEN, telegram_chat_id="42")
    monkeypatch.setattr(watchdog, "get_settings", lambda: configured)
    assert watchdog.main(["--test"], transport=telegram.transport) == 0
    assert "alerte d'essai" in json.loads(telegram.requests[0].content)["text"]
    assert "Voies qui ont abouti : telegram" in capsys.readouterr().out
    monkeypatch.setattr(watchdog, "get_settings", lambda: _settings())
    assert watchdog.main(["--test"]) == 1  # aucune voie configurée
    assert watchdog.main([]) == 2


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
                # plan gratuit : la tâche passe sans rien relever, ce n'est pas une panne
                JobRun(
                    job_name="odds_snapshots",
                    status="skipped",
                    started_at=NOW - timedelta(minutes=10),
                ),
                # échec noté par la tâche elle-même (conflit de publication) : motif dans details
                JobRun(
                    job_name="publish_hashes",
                    status="failed",
                    started_at=NOW - timedelta(hours=8),
                    details={"error": "le dépôt public contredit la base"},
                ),
                # tuée par sa limite de temps : restée « running »
                JobRun(
                    job_name="night_sync", status="running", started_at=NOW - timedelta(hours=6)
                ),
            ]
        )
    async with AsyncSession(engine) as session:
        recent = await watchdog.check_jobs(session, NOW, watching_since=NOW - timedelta(hours=1))
        installed = await watchdog.check_jobs(
            session, NOW, watching_since=NOW - timedelta(hours=30)
        )
        month = NOW - timedelta(days=30)
        everything = await watchdog.check_jobs(session, NOW, watching_since=month)
        configured = await watchdog.check_jobs(
            session,
            NOW,
            watching_since=month,
            disabled=frozenset({"publish_hashes", "weekly_retrain"}),
        )
    by_key = {p.key: p.message for p in recent}
    assert set(by_key) == {
        "job-failed:seal",
        "job-missing:near_kickoff",
        "job-failed:publish_hashes",
        "job-stuck:night_sync",
    }
    assert by_key["job-failed:seal"] == (
        "Tâche « seal » en échec (2026-12-27 00:00 UTC) : TypeError: boom"
    )
    assert by_key["job-failed:publish_hashes"].endswith(") : le dépôt public contredit la base")
    assert by_key["job-stuck:night_sync"] == (
        "Tâche « night_sync » démarrée le 2026-12-27 03:00 UTC et jamais terminée"
        " (interrompue : limite de temps ou arrêt du worker)."
    )
    assert "depuis 42 min (attendue toutes les 5 min)" in by_key["job-missing:near_kickoff"]
    # surveillance active depuis 30 h : les tâches quotidiennes jamais vues sont signalées
    assert {p.key for p in installed} - set(by_key) == {"job-missing:day_before"}
    # tâches désactivées (publication non configurée, réentraînement coupé) : rien à signaler
    assert {"job-failed:publish_hashes", "job-missing:weekly_retrain"} <= {
        p.key for p in everything
    }
    assert {p.key for p in everything} - {p.key for p in configured} == {
        "job-failed:publish_hashes",
        "job-missing:weekly_retrain",
    }


async def test_finished_matches_without_shots_on_target(migrated: tuple[AsyncEngine, str]) -> None:
    """Détail non lu (plan expiré, night_sync en panne) : alerte au-delà de 5 % des matchs."""
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        comp = Competition(api_sports_id=39, name="Premier League", kind="league")
        session.add(comp)
        await session.flush()
        season = Season(competition_id=comp.id, year=2026)
        # saison dont le fournisseur ne fournit pas les statistiques : la donnée n'existe pas
        uncovered = Season(
            competition_id=comp.id, year=2025, coverage={"fixtures": {"statistics_fixtures": False}}
        )
        home = Team(internal_key="ENG:Alpha", name="Alpha")
        away = Team(internal_key="ENG:Beta", name="Beta")
        session.add_all([season, uncovered, home, away])
        await session.flush()

        def fixture(
            api_id: int, kickoff: datetime, status: str = "FT", of: Season = season
        ) -> Fixture:
            return Fixture(
                api_sports_id=api_id,
                competition_id=comp.id,
                season_id=of.id,
                kickoff_at=kickoff,
                status=status,
                home_team_id=home.id,
                away_team_id=away.id,
                is_neutral=False,
            )

        week = [fixture(700000 + i, NOW - timedelta(days=2, hours=4 * i)) for i in range(20)]
        # hors contrôle : trop récent (lu la nuit prochaine), trop ancien, pas encore joué, et
        # saison non couverte (ni au numérateur ni au dénominateur)
        others = [
            fixture(700100, NOW - timedelta(hours=10)),
            fixture(700101, NOW - timedelta(days=9)),
            fixture(700102, NOW + timedelta(days=1), status="NS"),
            *(fixture(700200 + i, NOW - timedelta(days=3), of=uncovered) for i in range(5)),
        ]
        session.add_all([*week, *others])
        await session.flush()
        for f in week[1:]:  # le premier match n'a pas de tirs cadrés : 1 sur 20, toléré
            session.add_all(
                TeamMatchStat(fixture_id=f.id, team_id=team, shots_on_target=4)
                for team in (home.id, away.id)
            )
        half, away_id = week[2].id, away.id  # 2026-12-25 01:00 UTC
    async with AsyncSession(engine) as session:
        assert await watchdog.check_details(session, NOW) == []
    async with AsyncSession(engine) as session, session.begin():
        # une seule équipe avec tirs cadrés : le match compte comme manquant
        await session.execute(
            delete(TeamMatchStat).where(
                TeamMatchStat.fixture_id == half, TeamMatchStat.team_id == away_id
            )
        )
    async with AsyncSession(engine) as session:
        [problem] = await watchdog.check_details(session, NOW)
    assert problem.key == "details-missing"
    assert problem.message.startswith(
        "Détail des matchs : 2 match(s) terminé(s) sur 20 cette semaine sans tirs cadrés"
        " (le plus ancien : 2026-12-25 01:00 UTC)."
    )


async def test_jobs_are_watched_only_with_beat(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        session.add(
            JobRun(
                job_name="seal",
                status="failed",
                started_at=NOW - timedelta(hours=9),
                error="TypeError: boom",
            )
        )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    state = watchdog.MemoryAlertState()
    roomy = lambda _: (100, 10, 90)  # noqa: E731
    # serveur de production avant la reprise de l'historique : aucune tâche attendue, et le
    # délai de grâce des tâches jamais exécutées n'est pas entamé
    idle = _settings(statpulse_mode="production")
    quiet = await watchdog.run(sessions, idle, state, now=NOW, disk_usage=roomy)
    assert quiet["problems"] == [] and state.started is None
    # tâches planifiées activées un mois plus tard : seules les tâches déjà vues sont signalées
    later = NOW + timedelta(days=30)
    beat = _settings(statpulse_mode="production", statpulse_beat_enabled=True)
    watched = await watchdog.run(sessions, beat, state, now=later, disk_usage=roomy)
    assert watched["problems"] == ["job-failed:seal", "job-missing:seal"]
    assert state.started == later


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


async def test_unsent_alert_is_retried_next_pass(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    settings = _settings(alert_email_to="ops@example.org", alert_disk_threshold=0.8)
    state = watchdog.MemoryAlertState()
    full = lambda _: (100, 90, 10)  # noqa: E731
    failed = await watchdog.run(
        sessions, settings, state, now=NOW, disk_usage=full, mailer=BrokenMailer()
    )
    assert failed["new"] == 1 and failed["channels"] == [] and await state.active() == {}
    outbox = OutboxMailer()
    retried = await watchdog.run(
        sessions, settings, state, now=NOW + timedelta(minutes=5), disk_usage=full, mailer=outbox
    )
    assert retried["new"] == 1 and retried["channels"] == ["email"] and len(outbox.sent) == 1
    assert set(await state.active()) == {"disk"}
