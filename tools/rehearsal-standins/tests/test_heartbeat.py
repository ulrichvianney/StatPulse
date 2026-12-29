"""Faux service de surveillance : battements, échec signalé, silence, rétablissement."""

from __future__ import annotations

import threading
from collections.abc import Iterator

import pytest

from rehearsal_standins.heartbeat import Monitor, parse_timeouts, serve
from statpulse_providers.heartbeat import ping


class Clock:
    def __init__(self) -> None:
        self.value = 1_000_000.0

    def __call__(self) -> float:
        return self.value


@pytest.fixture
def standin() -> Iterator[tuple[str, Monitor, Clock, list[tuple[str, str]]]]:
    sent: list[tuple[str, str]] = []
    clock = Clock()
    monitor = Monitor(lambda s, b: sent.append((s, b)), timeouts={"worker": 120}, clock=clock)
    httpd = serve(monitor, "127.0.0.1", 0, sweep_every=3600)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", monitor, clock, sent
    httpd.shutdown()
    httpd.server_close()


async def test_silence_fail_and_recovery_send_emails(
    standin: tuple[str, Monitor, Clock, list[tuple[str, str]]],
) -> None:
    base, monitor, clock, sent = standin
    await ping(f"{base}/ping/worker", message="ok")  # le client de production
    monitor.sweep()
    assert sent == [] and monitor.state()[0]["status"] == "up"
    clock.value += 121  # worker arrêté : plus de battement
    monitor.sweep()
    monitor.sweep()  # une seule alerte tant que le silence dure
    assert [s for s, _ in sent] == ["[surveillance] worker : silence"]
    await ping(f"{base}/ping/worker", message="reparti")
    assert sent[-1][0] == "[surveillance] worker : rétabli"
    await ping(f"{base}/ping/backup", fail=True, message="sauvegarde StatPulse en échec")
    assert sent[-1] == ("[surveillance] backup : échec signalé", "sauvegarde StatPulse en échec")


def test_timeouts_are_parsed() -> None:
    assert parse_timeouts("worker=120, backup=90000") == {"worker": 120.0, "backup": 90000.0}
    assert parse_timeouts("") == {}
