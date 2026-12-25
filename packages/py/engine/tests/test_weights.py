"""Importance des joueurs et absences pondérées : mêmes valeurs que le prototype."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from engine_support import Prototype

from statpulse_engine.weights import SeasonStatRow, player_importance, weighted_absences

# (joueur, équipe, poste, minutes, buts, passes) pour la saison 2023 en Premier League (id 39)
STATS_2023 = [
    (1, 10, "Goalkeeper", 3420, 0, 0),
    (2, 10, "Defender", 3000, 2, 1),
    (3, 10, "Midfielder", 2500, 4, 6),
    (4, 10, "Attacker", 2800, 18, 5),
    (4, 20, "Attacker", 400, 1, 0),  # même joueur transféré : parts cumulées
    (5, 20, "Attacker", 1500, 6, 2),
    (6, 20, "Defender", 0, 0, 0),  # n'a pas joué
    (7, 10, "Midfielder", 1200, 0, 0),  # aucun but ni passe
]


def _write_prototype_stats(directory: Path) -> None:
    by_player: dict[int, list[dict[str, object]]] = {}
    for pid, team, pos, minutes, goals, assists in STATS_2023:
        by_player.setdefault(pid, []).append(
            {
                "league": {"id": 39, "season": 2023},
                "team": {"id": team},
                "games": {"position": pos, "minutes": minutes},
                "goals": {"total": goals, "assists": assists},
            }
        )
    body = {
        "errors": [],
        "response": [{"player": {"id": pid}, "statistics": st} for pid, st in by_player.items()],
    }
    (directory / "players__x.json").write_text(json.dumps(body), encoding="utf-8")


def _engine_importance() -> dict[tuple[int, int], object]:
    rows = [SeasonStatRow(2023, p, t, pos, m, g, a) for p, t, pos, m, g, a in STATS_2023]
    return player_importance(rows)  # type: ignore[return-value]


def test_player_importance_matches_prototype(prototype: Prototype, tmp_path: Path) -> None:
    _write_prototype_stats(tmp_path)
    prototype.player_weights.API2 = str(tmp_path)  # type: ignore[attr-defined]
    ref = prototype.player_weights.player_season_stats().set_index(["season", "pid"])
    got = player_importance(
        SeasonStatRow(2023, p, t, pos, m, g, a) for p, t, pos, m, g, a in STATS_2023
    )
    assert set(got) == {(int(s), int(p)) for s, p in ref.index}
    for (season, pid), imp in got.items():
        r = ref.loc[(season, pid)]
        assert imp.min_share == pytest.approx(r.min_share, abs=1e-12)
        assert imp.ga_share == pytest.approx(r.ga_share, abs=1e-12)
        assert imp.position_group == prototype.player_weights.GROUP.get(r.pos)


@pytest.mark.parametrize(
    "absentees",
    [
        [(1, "Missing Fixture"), (4, "Questionable")],
        [(2, "Missing Fixture"), (3, "Missing Fixture"), (99, "Missing Fixture")],
        [(5, "Questionable"), (6, "Missing Fixture"), (7, "Unknown")],
        [],
    ],
)
def test_weighted_absences_match_prototype(
    prototype: Prototype, tmp_path: Path, absentees: list[tuple[int, str]]
) -> None:
    _write_prototype_stats(tmp_path)
    prototype.player_weights.API2 = str(tmp_path)  # type: ignore[attr-defined]
    matches = pd.DataFrame({"season": ["2024-25"]}, index=[0])
    fx = pd.DataFrame({"fid": [500], "home_api_id": [10], "away_api_id": [20]})
    inj = pd.DataFrame(
        [{"fid": 500, "team_api_id": 10, "player_id": p, "type": t} for p, t in absentees]
        + [{"fid": 500, "team_api_id": 20, "player_id": 5, "type": "Missing Fixture"}]
    )
    ref = prototype.player_weights.weighted_absences(matches, {500: 0}, fx, inj).iloc[0]
    got = weighted_absences(
        2024,
        absentees,
        player_importance(
            SeasonStatRow(2023, p, t, pos, m, g, a) for p, t, pos, m, g, a in STATS_2023
        ),
    )
    for feat in ("abs_gk", "abs_def", "abs_mid", "abs_att", "abs_ga"):
        assert got[feat] == pytest.approx(ref[f"home_{feat}"], abs=1e-12), feat


def test_unknown_players_and_other_seasons_are_ignored() -> None:
    importance = player_importance([SeasonStatRow(2023, 1, 10, "Goalkeeper", 3000, 0, 0)])
    # saison N-1 seulement : une absence en 2025 lit 2024, qui est absente
    assert weighted_absences(2025, [(1, "Missing Fixture")], importance)["abs_gk"] == 0.0
    assert weighted_absences(2024, [(1, "Missing Fixture")], importance)["abs_gk"] == 1.0
    assert weighted_absences(2024, [(1, "Questionable")], importance)["abs_gk"] == 0.5
