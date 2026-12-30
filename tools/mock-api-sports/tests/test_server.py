"""Serveur : enveloppe, en-têtes de quota, pannes simulées, plan gratuit, administration."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from mock_api_sports.sample import write_source
from mock_api_sports.server import SimClock, Simulator, State, serve
from mock_api_sports.source import load
from mock_api_sports.world import World

KEY = {"x-apisports-key": "cle-de-test"}


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[str, Simulator]]:
    clock = SimClock(datetime(2025, 6, 1, tzinfo=UTC), speed=0)
    world = World(load([write_source(tmp_path / "src")]), now=clock.now)
    sim = Simulator(world, State(limit=50, per_minute=0, day=date(2025, 6, 1)), clock)
    httpd = serve(sim, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", sim
    httpd.shutdown()
    httpd.server_close()


def get(base: str, path: str, **params: Any) -> httpx.Response:
    return httpx.get(base + path, params=params, headers=KEY, timeout=5)


def test_envelope_and_quota_headers(server: tuple[str, Simulator]) -> None:
    base, sim = server
    response = get(base, "/fixtures", league=39, season=2024)
    body = response.json()
    assert response.status_code == 200
    assert body["get"] == "fixtures" and body["errors"] == [] and body["results"] == 12
    assert response.headers["x-ratelimit-requests-limit"] == "50"
    assert response.headers["x-ratelimit-requests-remaining"] == "49"
    status = get(base, "/status").json()["response"]
    assert status["subscription"] == {"plan": "Pro", "end": "2025-07-01", "active": True}
    assert status["requests"] == {"current": 1, "limit_day": 50}  # /status ne compte pas
    assert sim.state.used == 1


def test_ids_by_twenty_pages_and_lineups(server: tuple[str, Simulator]) -> None:
    base, _ = server
    ids = [
        i["fixture"]["id"]
        for i in get(base, "/fixtures", league=39, season=2024).json()["response"]
    ]
    detail = get(base, "/fixtures", ids="-".join(map(str, ids))).json()
    assert detail["results"] == 12 and detail["response"][0]["statistics"]
    too_many = get(base, "/fixtures", ids="-".join(str(i) for i in range(21))).json()
    assert too_many["errors"] and too_many["response"] == []
    page = get(base, "/players", team=9101, season=2024, page=1).json()
    assert page["paging"] == {"current": 1, "total": 1} and page["results"] == 18
    assert get(base, "/fixtures/lineups", fixture=ids[0]).json()["results"] == 2
    day = get(base, "/fixtures", date="2024-08-17").json()
    assert [i["fixture"]["id"] for i in day["response"]] == [ids[0]]


def test_missing_key_is_an_error_in_200(server: tuple[str, Simulator]) -> None:
    base, sim = server
    response = httpx.get(base + "/fixtures", params={"league": 39, "season": 2024}, timeout=5)
    assert response.status_code == 200 and "token" in response.json()["errors"]
    assert sim.state.used == 0


def test_daily_quota_and_per_minute_limit(server: tuple[str, Simulator]) -> None:
    base, sim = server
    sim.state.used = 50
    body = get(base, "/leagues", id=39).json()
    assert "request limit for the day" in body["errors"]["requests"]
    sim.state.used, sim.state.per_minute = 0, 2
    assert not get(base, "/leagues", id=39).json()["errors"]
    assert not get(base, "/leagues", id=39).json()["errors"]
    assert "rateLimit" in get(base, "/leagues", id=39).json()["errors"]


def test_daily_quota_follows_the_simulator_clock(server: tuple[str, Simulator]) -> None:
    """Horloge pilotée : le quota repart à zéro à minuit simulé, comme l'application, qui
    compte aussi en jours pilotés pendant la répétition."""
    base, sim = server
    sim.state.used = 50
    assert "requests" in get(base, "/leagues", id=39).json()["errors"]
    reply = httpx.post(base + "/__mock/clock", json={"now": "2025-06-02T00:01:00Z", "speed": 0})
    assert reply.status_code == 200
    assert not get(base, "/leagues", id=39).json()["errors"]
    assert sim.state.day == date(2025, 6, 2) and sim.state.used == 1


@pytest.mark.parametrize(
    ("mode", "check"),
    [
        (
            "errors",
            lambda r: r.status_code == 200 and r.json()["errors"] and not r.json()["response"],
        ),
        ("http429", lambda r: r.status_code == 429),
        ("http500", lambda r: r.status_code == 500),
        ("ratelimit", lambda r: "rateLimit" in r.json()["errors"]),
        ("quota", lambda r: "requests" in r.json()["errors"]),
    ],
)
def test_faults_answer_once_then_recover(
    server: tuple[str, Simulator], mode: str, check: Any
) -> None:
    base, _ = server
    httpx.post(base + "/__mock/faults", json={"mode": mode, "path": "/fixtures", "times": 1})
    assert get(base, "/leagues", id=39).json()["errors"] == []  # autre chemin : intact
    assert check(get(base, "/fixtures", league=39, season=2024))
    assert get(base, "/fixtures", league=39, season=2024).json()["results"] == 12


def test_drop_cuts_the_connection(server: tuple[str, Simulator]) -> None:
    base, _ = server
    httpx.post(base + "/__mock/faults", json={"mode": "drop", "times": 2})
    for _ in range(2):
        with pytest.raises(httpx.TransportError):
            get(base, "/leagues", id=39)
    assert get(base, "/leagues", id=39).status_code == 200


def test_free_plan_refusals(server: tuple[str, Simulator]) -> None:
    base, _ = server
    httpx.post(base + "/__mock/plan", json={"plan": "Free"})
    assert "Ids" in get(base, "/fixtures", ids="1-2").json()["errors"]["plan"]
    assert get(base, "/fixtures", league=39, season=2025).json()["errors"]["plan"]
    assert get(base, "/fixtures", league=39, season=2024).json()["errors"] == []
    assert get(base, "/status").json()["response"]["subscription"]["plan"] == "Free"


def test_admin_clock_moves_matches_forward(server: tuple[str, Simulator]) -> None:
    base, _ = server
    httpx.post(base + "/__mock/clock", json={"now": "2024-08-17T13:00:00+00:00", "speed": 0})
    first = get(base, "/fixtures", date="2024-08-17").json()["response"][0]
    assert first["fixture"]["status"]["short"] == "NS" and first["goals"]["home"] is None
    state = httpx.post(
        base + "/__mock/clock", json={"now": "2024-08-17T18:00:00+00:00", "speed": 0}
    ).json()
    assert state["now"].startswith("2024-08-17T18:00")
    first = get(base, "/fixtures", date="2024-08-17").json()["response"][0]
    assert first["fixture"]["status"]["short"] == "FT"
    real = httpx.post(base + "/__mock/reset").json()
    assert abs(datetime.fromisoformat(real["now"]) - datetime.now(UTC)) < timedelta(minutes=1)


def test_logo_needs_no_key_and_is_not_counted(server: tuple[str, Simulator]) -> None:
    base, sim = server
    response = httpx.get(base + "/football/teams/9101.png", timeout=5)
    assert response.status_code == 200 and response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG") and sim.state.used == 0


def test_admin_rejects_invalid_values(server: tuple[str, Simulator]) -> None:
    base, sim = server
    assert httpx.post(base + "/__mock/quota", json={"used": "abc"}).status_code == 400
    assert httpx.post(base + "/__mock/quota", json={"used": -1}).status_code == 400
    assert httpx.post(base + "/__mock/clock", json={"now": "pas une date"}).status_code == 400
    assert httpx.post(base + "/__mock/faults", json={"mode": "drop", "times": 0}).status_code == 400
    assert httpx.post(base + "/__mock/faults", json={"mode": "inconnu"}).status_code == 400
    assert sim.state.faults == [] and sim.state.used == 0
    naive = httpx.post(base + "/__mock/clock", json={"now": "2024-08-17T13:00:00", "speed": 0})
    assert naive.json()["now"] == "2024-08-17T13:00:00+00:00"  # sans fuseau : UTC
