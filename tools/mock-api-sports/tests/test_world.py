"""Monde simulé : décalage, horloge, détail synthétique cohérent, déterminisme."""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mock_api_sports import synth
from mock_api_sports.sample import TEAMS, envelope, fixtures, write_source
from mock_api_sports.source import load
from mock_api_sports.world import World, api_season

KICKOFF = datetime(2024, 8, 17, 14, 0, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.value = now

    def __call__(self) -> datetime:
        return self.value


@pytest.fixture
def source_dir(tmp_path: Path) -> Path:
    return write_source(tmp_path / "src")


def world(source_dir: Path, now: datetime, shift: int | str = 0) -> World:
    return World(load([source_dir]), shift_years=shift, now=Clock(now))


def test_errors_are_skipped_and_zip_is_read(source_dir: Path, tmp_path: Path) -> None:
    source = load([source_dir])
    assert source.counts["skipped_errors"] == 1
    assert len(source.fixtures) == 12 and len(source.players) == 4
    archive = tmp_path / "src.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for file in source_dir.glob("*.json"):
            z.write(file, f"api_cache/{file.name}")
    assert load([archive]).summary() == source.summary()


def test_auto_shift_makes_the_latest_season_current(source_dir: Path) -> None:
    now = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    w = world(source_dir, now, "auto")
    assert w.shift_years == api_season(now.date()) - 2024 == 2
    first = w.fixtures_of(39, 2026)[0]
    kickoff = datetime.fromisoformat(first["fixture"]["date"])
    assert kickoff == KICKOFF + timedelta(days=728)
    assert kickoff.weekday() == KICKOFF.weekday()
    assert first["league"]["season"] == 2026
    assert w.fixtures_of(39, 2024) == []
    current = [s for s in w.leagues(39)[0]["seasons"] if s["current"]]
    assert [s["year"] for s in current] == [2026]


def test_status_follows_the_clock(source_dir: Path) -> None:
    clock = Clock(KICKOFF - timedelta(hours=1))
    w = World(load([source_dir]), now=clock)
    match = w.matches[min(w.matches)]
    before = w.render(match, clock())
    assert before["fixture"]["status"]["short"] == "NS"
    assert before["goals"] == {"home": None, "away": None}
    assert before["score"]["fulltime"] == {"home": None, "away": None}
    clock.value = KICKOFF + timedelta(minutes=30)
    live = w.render(match, clock())
    assert live["fixture"]["status"]["short"] == "1H"
    assert 0 <= live["goals"]["home"] <= 2 and live["score"]["fulltime"]["home"] is None
    clock.value = KICKOFF + timedelta(hours=3)
    after = w.render(match, clock())
    assert after["fixture"]["status"]["short"] == "FT"
    assert after["goals"] == {"home": 2, "away": 1}


def test_lineups_are_published_before_kickoff_without_the_absent(source_dir: Path) -> None:
    clock = Clock(KICKOFF - timedelta(hours=2))
    w = World(load([source_dir]), now=clock)
    match_id = min(w.matches)
    assert w.lineups(match_id) == []
    clock.value = KICKOFF - timedelta(minutes=45)
    [detail] = w.fixtures_ids([match_id])
    assert detail["statistics"] == [] and detail["players"] == []
    home = detail["lineups"][0]
    xi = [e["player"]["id"] for e in home["startXI"]]
    assert len(xi) == 11 and len(set(xi)) == 11
    assert 9101 * 1000 + 15 not in xi  # absent (« Missing Fixture »)
    assert [e["player"]["pos"] for e in home["startXI"]].count("G") == 1
    assert home["formation"] == "4-3-3"


def test_finished_match_details_are_consistent(source_dir: Path) -> None:
    w = world(source_dir, KICKOFF + timedelta(days=365))
    for item in w.fixtures_ids(sorted(w.matches)):
        goals = item["goals"]
        for side, block in zip(("home", "away"), item["statistics"], strict=True):
            stats = {s["type"]: s["value"] for s in block["statistics"]}
            assert stats["Shots on Goal"] >= goals[side]
            assert stats["Total Shots"] >= stats["Shots on Goal"]
        for side, block in zip(("home", "away"), item["players"], strict=True):
            scored = sum(p["statistics"][0]["goals"]["total"] or 0 for p in block["players"])
            assert scored == goals[side]
        assert (
            sum(1 for e in item["events"] if e["type"] == "Goal") == goals["home"] + goals["away"]
        )


def test_everything_is_deterministic(source_dir: Path) -> None:
    now = KICKOFF + timedelta(days=30)
    a, b = world(source_dir, now), world(source_dir, now)
    ids = sorted(a.matches)
    assert json.dumps(a.fixtures_ids(ids)) == json.dumps(b.fixtures_ids(ids))
    assert a.players(9101, 2024) == b.players(9101, 2024)
    assert json.dumps(a.odds(ids[5], 1)) == json.dumps(b.odds(ids[5], 1))


def test_odds_have_a_margin_and_drift_by_day(source_dir: Path) -> None:
    clock = Clock(KICKOFF - timedelta(days=20))
    w = World(load([source_dir]), now=clock)
    match_id = min(w.matches)
    assert w.odds(match_id, 1) == []  # trop tôt
    clock.value = KICKOFF - timedelta(days=1, hours=2)
    [day_before] = w.odds(match_id, 1)
    for book in day_before["bookmakers"]:
        values = book["bets"][0]["values"]
        assert [v["value"] for v in values] == ["Home", "Draw", "Away"]
        overround = sum(1 / float(v["odd"]) for v in values)
        assert 1.03 < overround < 1.09
    clock.value = KICKOFF - timedelta(minutes=45)
    [late] = w.odds(match_id, 1)
    assert late["bookmakers"] != day_before["bookmakers"]
    assert w.odds(match_id, 5) == []  # un seul marché : 1N2


def test_current_season_player_stats_are_scaled(source_dir: Path) -> None:
    clock = Clock(KICKOFF + timedelta(days=7 * 6 - 1))  # 6 des 12 matchs joués
    w = World(load([source_dir]), now=clock)
    full = {
        i["player"]["id"]: i
        for i in World(load([source_dir]), now=Clock(KICKOFF + timedelta(days=400))).players(
            9101, 2024
        )
    }
    for item in w.players(9101, 2024):
        stat = item["statistics"][0]["games"]
        complete = full[item["player"]["id"]]["statistics"][0]["games"]
        assert stat["minutes"] <= complete["minutes"]
    assert w._season_share(9101, 2024) == 4 / 6  # 9101 joue 6 matchs, 4 déjà terminés


def test_player_stats_cover_every_competition_played(source_dir: Path) -> None:
    """Comme le vrai /players?team=&season= : une entrée par compétition suivie jouée dans la
    saison, coupe d'Europe comprise, même si la source n'a que le championnat ; un club vu
    seulement en coupe d'Europe a ses joueurs rangés sous cette coupe."""
    cup = fixtures()[0]
    cup["fixture"]["id"] = 990001
    cup["league"] = {**cup["league"], "id": 2, "name": "UEFA Champions League", "country": "World"}
    cup["teams"]["away"] = {**cup["teams"]["away"], "id": 777, "name": "Cup Only FC"}
    (source_dir / "fixtures__league-2_season-2024.json").write_text(
        json.dumps(envelope("fixtures", {"league": "2", "season": "2024"}, [cup])),
        encoding="utf-8",
    )
    w = world(source_dir, KICKOFF + timedelta(days=400))
    for item in w.players(cup["teams"]["home"]["id"], 2024):
        by_league = {s["league"]["id"]: s for s in item["statistics"]}
        assert {39, 2} <= set(by_league)
        assert by_league[2]["league"]["season"] == 2024
        assert by_league[2]["games"]["minutes"] <= by_league[39]["games"]["minutes"]
    cup_only = w.players(777, 2024)
    assert cup_only and all([s["league"]["id"] for s in i["statistics"]] == [2] for i in cup_only)


def test_unknown_team_gets_a_synthetic_squad(source_dir: Path) -> None:
    w = world(source_dir, KICKOFF)
    squad = w.squad(777, 2024)
    assert len(squad) == 23
    assert all(p.id >= synth.SYNTHETIC_PLAYER_BASE for p in squad)
    assert set(TEAMS) <= {t["team"]["id"] for t in w.teams(39, 2024)}


def test_logo_is_a_valid_png() -> None:
    from statpulse_providers.media import check_png

    media = check_png(synth.logo_png(9101))
    assert media.content_type == "image/png"
    assert synth.logo_png(9101) == synth.logo_png(9101) != synth.logo_png(9102)


def test_unplayed_and_decided_matches_are_not_scored(source_dir: Path) -> None:
    clock = Clock(KICKOFF - timedelta(hours=1))
    w = World(load([source_dir]), now=clock)
    unplayed, decided = (w.matches[i] for i in sorted(w.matches)[:2])
    unplayed.item["fixture"]["status"] = {"long": "Not Started", "short": "NS", "elapsed": None}
    unplayed.item["goals"] = {"home": None, "away": None}
    decided.item["fixture"]["status"] = {"long": "Technical Loss", "short": "AWD", "elapsed": None}
    clock.value = KICKOFF + timedelta(hours=1)
    assert w.render(unplayed, clock())["fixture"]["status"]["short"] == "NS"
    clock.value = KICKOFF + timedelta(hours=4)
    assert w.render(unplayed, clock())["fixture"]["status"]["short"] == "PST"
    assert w.lineups(unplayed.id) == []
    awarded = w.render(decided, clock(), detail=True)
    assert awarded["fixture"]["status"] == {
        "long": "Technical Loss",
        "short": "AWD",
        "elapsed": None,
    }
    assert awarded["score"]["fulltime"] == decided.item["score"]["fulltime"]
    assert awarded["lineups"] == [] and awarded["statistics"] == []
