from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from statpulse_ingest import sync as ingest_sync
from statpulse_worker import tasks
from statpulse_worker.app import EXAMPLE_BEAT_SCHEDULE, app
from statpulse_worker.tasks import ping


def test_ping() -> None:
    assert ping() == "pong"


def test_beat_schedule_disabled_by_default() -> None:
    assert app.conf.beat_schedule == {}
    assert EXAMPLE_BEAT_SCHEDULE["ping-every-minute"]["task"] == "statpulse.ping"


def test_ingestion_tasks_are_registered() -> None:
    names = set(app.tasks)
    assert {
        "statpulse.sync_reference",
        "statpulse.sync_fixtures",
        "statpulse.sync_fixtures_by_date",
        "statpulse.sync_injuries",
        "statpulse.sync_player_stats",
        "statpulse.backfill",
    } <= names


def test_tasks_delegate_to_ingest_functions(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, tuple[Any, ...]]] = []

    @asynccontextmanager
    async def fake_runtime(*, quick: bool = False) -> AsyncIterator[tuple[str, str]]:
        assert not quick  # l'ingestion lit le plan et retente les connexions coupées
        yield "sessions", "provider"

    def fake(name: str) -> Any:
        async def _fn(sessions: Any, provider: Any, *args: Any) -> dict[str, Any]:
            calls.append((name, (sessions, provider, *args)))
            return {"ok": name}

        return _fn

    monkeypatch.setattr(tasks, "runtime", fake_runtime)
    for name in (
        "sync_reference",
        "sync_fixtures",
        "sync_fixtures_by_date",
        "sync_injuries",
        "sync_player_stats",
        "backfill",
    ):
        monkeypatch.setattr(ingest_sync, name, fake(name))

    assert tasks.sync_reference(39, 2024) == {"ok": "sync_reference"}
    assert tasks.sync_fixtures_by_date("2024-08-17")["ok"] == "sync_fixtures_by_date"
    assert tasks.backfill([39], [2024])["ok"] == "backfill"
    assert calls[0] == ("sync_reference", ("sessions", "provider", 39, 2024))
    assert calls[1][1][2].isoformat() == "2024-08-17"
    assert calls[2] == ("backfill", ("sessions", "provider", [39], [2024]))
