"""Source entièrement synthétique (aucune donnée réelle) : tests du simulateur et démonstration.

Une compétition (Premier League, id 39), une saison, quatre équipes inventées (9101 à 9104) qui
se rencontrent en aller-retour : 12 matchs, un par semaine à partir du `start`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

TEAMS = {
    9101: "Alpha Test FC",
    9102: "Beta Test United",
    9103: "Gamma Test Town",
    9104: "Delta Test City",
}
SCORES = [
    (2, 1),
    (0, 0),
    (3, 2),
    (1, 1),
    (0, 2),
    (4, 0),
    (1, 0),
    (2, 2),
    (0, 1),
    (1, 3),
    (2, 0),
    (1, 1),
]


def envelope(
    get: str, params: dict[str, Any], response: list[Any], errors: Any = None
) -> dict[str, Any]:
    return {
        "get": get,
        "parameters": params,
        "errors": errors or [],
        "results": len(response),
        "paging": {"current": 1, "total": 1},
        "response": response,
    }


def fixtures(season: int = 2024, start: datetime | None = None) -> list[dict[str, Any]]:
    start = start or datetime(season, 8, 17, 14, 0, tzinfo=UTC)
    ids = sorted(TEAMS)
    pairs = [(h, a) for h in ids for a in ids if h != a]
    out = []
    for n, ((home, away), (gh, ga)) in enumerate(zip(pairs, SCORES, strict=True)):
        kickoff = start + timedelta(days=7 * n)
        out.append(
            {
                "fixture": {
                    "id": 910000 + season * 100 + n,
                    "referee": None,
                    "timezone": "UTC",
                    "date": kickoff.isoformat(),
                    "timestamp": int(kickoff.timestamp()),
                    "periods": {
                        "first": int(kickoff.timestamp()),
                        "second": int(kickoff.timestamp()) + 3600,
                    },
                    "venue": {"id": None, "name": None, "city": None},
                    "status": {
                        "long": "Match Finished",
                        "short": "FT",
                        "elapsed": 90,
                        "extra": None,
                    },
                },
                "league": {
                    "id": 39,
                    "name": "Premier League",
                    "country": "England",
                    "season": season,
                    "round": f"Regular Season - {n + 1}",
                },
                "teams": {
                    "home": {
                        "id": home,
                        "name": TEAMS[home],
                        "logo": None,
                        "winner": gh > ga if gh != ga else None,
                    },
                    "away": {
                        "id": away,
                        "name": TEAMS[away],
                        "logo": None,
                        "winner": ga > gh if gh != ga else None,
                    },
                },
                "goals": {"home": gh, "away": ga},
                "score": {
                    "halftime": {"home": gh // 2, "away": ga // 2},
                    "fulltime": {"home": gh, "away": ga},
                    "extratime": {"home": None, "away": None},
                    "penalty": {"home": None, "away": None},
                },
            }
        )
    return out


def players(team: int, season: int) -> list[dict[str, Any]]:
    layout = ["Goalkeeper"] * 2 + ["Defender"] * 6 + ["Midfielder"] * 6 + ["Attacker"] * 4
    out = []
    for n, position in enumerate(layout, start=1):
        pid = team * 1000 + n
        out.append(
            {
                "player": {
                    "id": pid,
                    "name": f"Joueur {pid}",
                    "firstname": "J",
                    "lastname": str(pid),
                    "birth": {"date": "1998-01-01"},
                    "nationality": "England",
                },
                "statistics": [
                    {
                        "team": {"id": team, "name": TEAMS[team]},
                        "league": {"id": 39, "season": season},
                        "games": {
                            "appearences": 30 - n,
                            "lineups": 28 - n,
                            "minutes": 2700 - 90 * n,
                            "position": position,
                            "rating": "6.9",
                        },
                        "goals": {"total": 10 if position == "Attacker" else 1, "assists": 2},
                    }
                ],
            }
        )
    return out


def write_source(folder: Path, season: int = 2024, start: datetime | None = None) -> Path:
    """Écrit la source (avec une réponse en erreur, à ignorer) ; rend le dossier."""
    folder.mkdir(parents=True, exist_ok=True)
    items = fixtures(season, start)
    docs = {
        f"fixtures__league-39_season-{season}": envelope(
            "fixtures", {"league": "39", "season": str(season)}, items
        ),
        f"teams__league-39_season-{season}": envelope(
            "teams",
            {"league": "39", "season": str(season)},
            [
                {"team": {"id": t, "name": n, "country": "England"}, "venue": {"id": None}}
                for t, n in TEAMS.items()
            ],
        ),
        f"injuries__league-39_season-{season}": envelope(
            "injuries",
            {"league": "39", "season": str(season)},
            [
                {
                    "player": {
                        "id": 9101 * 1000 + 15,
                        "name": "Joueur absent",
                        "type": "Missing Fixture",
                        "reason": "Knee Injury",
                    },
                    "team": {"id": 9101, "name": TEAMS[9101]},
                    "fixture": {
                        "id": items[0]["fixture"]["id"],
                        "date": items[0]["fixture"]["date"],
                        "timestamp": items[0]["fixture"]["timestamp"],
                    },
                    "league": {"id": 39, "season": season},
                }
            ],
        ),
        "fixtures__ids-1-2": envelope(
            "fixtures",
            {"ids": "1-2"},
            [],
            errors={"plan": "Free plans do not have access to the Ids parameter."},
        ),
    }
    for team in TEAMS:
        docs[f"players__page-1_season-{season}_team-{team}"] = envelope(
            "players", {"team": str(team), "season": str(season), "page": 1}, players(team, season)
        )
    for name, body in docs.items():
        (folder / f"{name}.json").write_text(json.dumps(body), encoding="utf-8")
    return folder
