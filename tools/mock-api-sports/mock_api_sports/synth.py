"""Données synthétiques déterministes : ce que le plan gratuit ne donne pas.

Tout est tiré d'un générateur initialisé par un hash de ce qu'il décrit (match, équipe,
joueur) : deux lancements donnent exactement les mêmes réponses.

- tirs cadrés et statistiques d'équipe cohérents avec les buts (tirs cadrés ≥ buts) ;
- compositions dérivées des statistiques de saison des joueurs (temps de jeu, poste), sans
  les absents du match ;
- statistiques par joueur et événements « but » dont la somme est le score ;
- cotes 1N2 dérivées de la force des équipes sur la saison, avec une marge (CLV interne
  seulement : jamais affichées) ;
- effectif synthétique pour une équipe sans statistiques joueurs ;
- logo : une image PNG unie (jamais un vrai logo).
"""

from __future__ import annotations

import hashlib
import math
import random
import struct
import zlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

Item = dict[str, Any]

POSITIONS = ("Goalkeeper", "Defender", "Midfielder", "Attacker")
POS_CODE = {"Goalkeeper": "G", "Defender": "D", "Midfielder": "M", "Attacker": "F"}
FORMATION = (("Goalkeeper", 1), ("Defender", 4), ("Midfielder", 3), ("Attacker", 3))
FORMATION_NAME = "4-3-3"
BENCH = 9
SYNTHETIC_PLAYER_BASE = 80_000_000  # identifiants de joueurs synthétiques : hors de la plage réelle
BOOKMAKERS = ((9001, "Simulated Book A", 0.050), (9002, "Simulated Book B", 0.065))


def rng(*parts: object) -> random.Random:
    digest = hashlib.sha256(":".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


# --- effectifs ------------------------------------------------------------------------


@dataclass(frozen=True)
class SquadPlayer:
    id: int
    name: str
    position: str
    minutes: int
    goals: int
    item: Item | None  # réponse /players d'origine (None : joueur synthétique)


def _team_stat(item: Item, team_id: int) -> Item:
    for stat in item.get("statistics") or []:
        if ((stat or {}).get("team") or {}).get("id") == team_id:
            return stat or {}
    return {}


def squad_from_players(team_id: int, players: Iterable[Item]) -> list[SquadPlayer]:
    """Effectif d'une équipe depuis les statistiques de saison (minutes jouées pour elle)."""
    squad: dict[int, SquadPlayer] = {}
    for item in players:
        player = item.get("player") or {}
        if player.get("id") is None:
            continue
        minutes = goals = 0
        position = None
        for stat in item.get("statistics") or []:
            stat = stat or {}
            if (stat.get("team") or {}).get("id") != team_id:
                continue
            games, scored = stat.get("games") or {}, stat.get("goals") or {}
            minutes += int(games.get("minutes") or 0)
            goals += int(scored.get("total") or 0)
            position = position or games.get("position")
        if position not in POSITIONS:
            position = "Midfielder"
        pid = int(player["id"])
        squad[pid] = SquadPlayer(
            pid, str(player.get("name") or pid), position, minutes, goals, item
        )
    return sorted(squad.values(), key=lambda p: (-p.minutes, p.id))


def synthetic_squad(team_id: int, team_name: str) -> list[SquadPlayer]:
    """23 joueurs inventés (3 gardiens, 8 défenseurs, 7 milieux, 5 attaquants)."""
    layout = (("Goalkeeper", 3), ("Defender", 8), ("Midfielder", 7), ("Attacker", 5))
    squad: list[SquadPlayer] = []
    n = 0
    for position, count in layout:
        for k in range(count):
            n += 1
            r = rng("squad", team_id, n)
            minutes = max(0, int(r.gauss(1800 if k < (count + 1) // 2 + 1 else 700, 400)))
            squad.append(
                SquadPlayer(
                    SYNTHETIC_PLAYER_BASE + team_id * 100 + n,
                    f"{team_name} Player {n}",
                    position,
                    minutes,
                    0,
                    None,
                )
            )
    return sorted(squad, key=lambda p: (-p.minutes, p.id))


def synthetic_player_item(player: SquadPlayer, team: Item, league: Item, season: int) -> Item:
    """Réponse /players d'un joueur synthétique (statistiques de saison plausibles)."""
    r = rng("player-season", player.id, season)
    appearances = min(38, max(0, round(player.minutes / 80)))
    goals = {"Attacker": 0.35, "Midfielder": 0.12, "Defender": 0.04}.get(player.position, 0.0)
    return {
        "player": {
            "id": player.id,
            "name": player.name,
            "firstname": None,
            "lastname": player.name,
            "age": 18 + r.randint(0, 15),
            "birth": {"date": None, "place": None, "country": None},
            "nationality": None,
            "height": None,
            "weight": None,
            "injured": False,
            "photo": None,
        },
        "statistics": [
            {
                "team": {"id": team["id"], "name": team.get("name"), "logo": team.get("logo")},
                "league": {
                    "id": league["id"],
                    "name": league.get("name"),
                    "country": league.get("country"),
                    "season": season,
                },
                "games": {
                    "appearences": appearances,
                    "lineups": max(0, appearances - r.randint(0, 4)),
                    "minutes": player.minutes,
                    "number": None,
                    "position": player.position,
                    "rating": f"{6.4 + r.random() * 0.8:.6f}",
                    "captain": False,
                },
                "goals": {
                    "total": round(appearances * goals * (0.6 + r.random() * 0.8)),
                    "conceded": 0,
                    "assists": round(appearances * goals * 0.6 * r.random()),
                    "saves": None,
                },
            }
        ],
    }


# --- compositions ---------------------------------------------------------------------


def lineup(
    fixture_id: int, team: Item, squad: Sequence[SquadPlayer], absent: set[int]
) -> tuple[list[SquadPlayer], list[SquadPlayer]]:
    """Titulaires (4-3-3) et remplaçants : les plus utilisés à chaque poste, sans les absents,
    avec un peu de rotation d'un match à l'autre."""
    r = rng("lineup", fixture_id, team["id"])
    available = [p for p in squad if p.id not in absent]
    starters: list[SquadPlayer] = []
    for position, count in FORMATION:
        pool = [p for p in available if p.position == position and p not in starters]
        if len(pool) > count and r.random() < 0.5:  # rotation : un titulaire habituel souffle
            pool.pop(r.randrange(min(len(pool), count)))
        starters.extend(pool[:count])
    for p in available:  # poste vide (effectif incomplet) : complété par les plus utilisés
        if len(starters) >= 11:
            break
        if p not in starters:
            starters.append(p)
    bench = [p for p in available if p not in starters][:BENCH]
    return starters[:11], bench


def lineup_block(
    fixture_id: int, team: Item, starters: Sequence[SquadPlayer], bench: Sequence[SquadPlayer]
) -> Item:
    def entry(p: SquadPlayer, number: int, grid: str | None) -> Item:
        return {
            "player": {
                "id": p.id,
                "name": p.name,
                "number": number,
                "pos": POS_CODE[p.position],
                "grid": grid,
            }
        }

    grids: list[str] = []
    for row, (_, count) in enumerate(FORMATION, start=1):
        grids.extend(f"{row}:{col}" for col in range(1, count + 1))
    numbers = _shirt_numbers(team["id"], [*starters, *bench])
    return {
        "team": {
            "id": team["id"],
            "name": team.get("name"),
            "logo": team.get("logo"),
            "colors": None,
        },
        "coach": {"id": None, "name": None, "photo": None},
        "formation": FORMATION_NAME,
        "startXI": [
            entry(p, numbers[p.id], grids[i] if i < len(grids) else None)
            for i, p in enumerate(starters)
        ],
        "substitutes": [entry(p, numbers[p.id], None) for p in bench],
    }


def _shirt_numbers(team_id: int, players: Sequence[SquadPlayer]) -> dict[int, int]:
    """Numéro stable par joueur et par équipe (1 pour un gardien quand c'est possible)."""
    used: set[int] = set()
    numbers: dict[int, int] = {}
    for p in sorted(players, key=lambda p: p.id):
        r = rng("shirt", team_id, p.id)
        number = 1 if p.position == "Goalkeeper" and 1 not in used else r.randint(2, 45)
        while number in used:
            number = number % 99 + 1
        used.add(number)
        numbers[p.id] = number
    return numbers


# --- statistiques et événements d'un match terminé ------------------------------------


def team_statistics(
    fixture_id: int, team: Item, goals: int, opponent_sot: int, conceded: int
) -> Item:
    """Statistiques d'équipe : « Shots on Goal » (tirs cadrés) ≥ buts, tirs cohérents, arrêts =
    tirs cadrés adverses moins buts encaissés."""
    r = rng("team-stats", fixture_id, team["id"])
    sot = shots_on_target(fixture_id, team["id"], goals)
    off, blocked = r.randint(2, 8), r.randint(0, 5)
    total = sot + off + blocked
    inside = min(total, round(total * (0.55 + 0.2 * r.random())))
    possession = 50 + r.randint(-15, 15)
    passes = 300 + possession * 5 + r.randint(-60, 60)
    accurate = round(passes * (0.72 + 0.15 * r.random()))
    saves = max(opponent_sot - conceded, 0)
    return {
        "team": {"id": team["id"], "name": team.get("name"), "logo": team.get("logo")},
        "statistics": [
            {"type": "Shots on Goal", "value": sot},
            {"type": "Shots off Goal", "value": off},
            {"type": "Total Shots", "value": total},
            {"type": "Blocked Shots", "value": blocked},
            {"type": "Shots insidebox", "value": inside},
            {"type": "Shots outsidebox", "value": total - inside},
            {"type": "Fouls", "value": r.randint(6, 16)},
            {"type": "Corner Kicks", "value": r.randint(1, 10)},
            {"type": "Offsides", "value": r.randint(0, 5)},
            {"type": "Ball Possession", "value": f"{possession}%"},
            {"type": "Yellow Cards", "value": r.randint(0, 4)},
            {"type": "Red Cards", "value": 1 if r.random() < 0.04 else 0},
            {"type": "Goalkeeper Saves", "value": saves},
            {"type": "Total passes", "value": passes},
            {"type": "Passes accurate", "value": accurate},
            {"type": "Passes %", "value": f"{round(100 * accurate / passes)}%"},
            {"type": "expected_goals", "value": f"{max(0.1, sot * 0.3 + r.random() * 0.4):.2f}"},
        ],
    }


def shots_on_target(fixture_id: int, team_id: int, goals: int) -> int:
    r = rng("sot", fixture_id, team_id)
    return goals + sum(1 for _ in range(7) if r.random() < 0.45)


def scorers(
    fixture_id: int, team_id: int, on_pitch: Sequence[SquadPlayer], goals: int
) -> list[tuple[SquadPlayer, SquadPlayer | None, int]]:
    """(buteur, passeur, minute) de chaque but, tirés parmi les joueurs de champ."""
    weights = {"Attacker": 5.0, "Midfielder": 2.5, "Defender": 0.8, "Goalkeeper": 0.0}
    field_players = [p for p in on_pitch if weights[p.position] > 0] or list(on_pitch)
    if not field_players or goals <= 0:
        return []
    r = rng("scorers", fixture_id, team_id)
    out: list[tuple[SquadPlayer, SquadPlayer | None, int]] = []
    minutes = sorted(r.randint(2, 90) for _ in range(goals))
    for minute in minutes:
        scorer = r.choices(field_players, [weights[p.position] or 1 for p in field_players])[0]
        others = [p for p in field_players if p.id != scorer.id]
        assist = r.choice(others) if others and r.random() < 0.7 else None
        out.append((scorer, assist, minute))
    return out


def substitutions(
    fixture_id: int, team_id: int, starters: Sequence[SquadPlayer], bench: Sequence[SquadPlayer]
) -> list[tuple[SquadPlayer, SquadPlayer, int]]:
    """(sortant, entrant, minute) : jusqu'à trois changements, jamais le gardien."""
    r = rng("subs", fixture_id, team_id)
    outs = [p for p in starters if p.position != "Goalkeeper"]
    ins = [p for p in bench if p.position != "Goalkeeper"]
    count = min(3, len(outs), len(ins))
    leaving = r.sample(outs, count) if count else []
    return [(leaving[i], ins[i], r.randint(55, 85)) for i in range(count)]


def player_statistics(
    fixture_id: int,
    team: Item,
    starters: Sequence[SquadPlayer],
    bench: Sequence[SquadPlayer],
    goals: int,
    sot: int,
) -> tuple[Item, list[Item]]:
    """Bloc `players` d'un match et événements (buts, changements) de cette équipe."""
    subs = substitutions(fixture_id, team["id"], starters, bench)
    minutes = {p.id: 90 for p in starters}
    for leaving, entering, minute in subs:
        minutes[leaving.id] = minute
        minutes[entering.id] = 90 - minute
    played = [p for p in [*starters, *bench] if p.id in minutes]
    goal_list = scorers(fixture_id, team["id"], played, goals)
    scored: dict[int, int] = {}
    assists: dict[int, int] = {}
    for scorer, assist, _ in goal_list:
        scored[scorer.id] = scored.get(scorer.id, 0) + 1
        if assist is not None:
            assists[assist.id] = assists.get(assist.id, 0) + 1
    shots_on = dict(scored)
    r = rng("player-shots", fixture_id, team["id"])
    outfield = [p for p in played if p.position != "Goalkeeper"] or played
    for _ in range(max(sot - sum(scored.values()), 0)):
        p = r.choice(outfield)
        shots_on[p.id] = shots_on.get(p.id, 0) + 1
    numbers = _shirt_numbers(team["id"], [*starters, *bench])
    entries: list[Item] = []
    for p in [*starters, *bench]:
        played_minutes = minutes.get(p.id)
        pr = rng("player-match", fixture_id, p.id)
        on = shots_on.get(p.id, 0)
        entries.append(
            {
                "player": {"id": p.id, "name": p.name, "photo": None},
                "statistics": [
                    {
                        "games": {
                            "minutes": played_minutes,
                            "number": numbers[p.id],
                            "position": POS_CODE[p.position],
                            "rating": (
                                f"{min(10.0, 6.0 + pr.random() * 1.5 + scored.get(p.id, 0)):.1f}"
                                if played_minutes
                                else None
                            ),
                            "captain": p is starters[0] if starters else False,
                            "substitute": p not in starters,
                        },
                        "offsides": None,
                        "shots": {
                            "total": on + pr.randint(0, 2) if played_minutes else None,
                            "on": on if played_minutes else None,
                        },
                        "goals": {
                            "total": scored.get(p.id) if played_minutes else None,
                            "conceded": 0,
                            "assists": assists.get(p.id) if played_minutes else None,
                            "saves": None,
                        },
                        "cards": {"yellow": 0, "red": 0},
                    }
                ],
            }
        )
    events: list[Item] = []
    for scorer, assist, minute in goal_list:
        events.append(
            {
                "time": {"elapsed": minute, "extra": None},
                "team": {"id": team["id"], "name": team.get("name"), "logo": team.get("logo")},
                "player": {"id": scorer.id, "name": scorer.name},
                "assist": {
                    "id": assist.id if assist else None,
                    "name": assist.name if assist else None,
                },
                "type": "Goal",
                "detail": "Normal Goal",
                "comments": None,
            }
        )
    for leaving, entering, minute in subs:
        events.append(
            {
                "time": {"elapsed": minute, "extra": None},
                "team": {"id": team["id"], "name": team.get("name"), "logo": team.get("logo")},
                "player": {"id": leaving.id, "name": leaving.name},
                "assist": {"id": entering.id, "name": entering.name},
                "type": "subst",
                "detail": "Substitution 1",
                "comments": None,
            }
        )
    block = {
        "team": {
            "id": team["id"],
            "name": team.get("name"),
            "logo": team.get("logo"),
            "update": None,
        },
        "players": entries,
    }
    return block, events


# --- cotes ----------------------------------------------------------------------------


def probabilities(home_strength: float, away_strength: float) -> tuple[float, float, float]:
    """1N2 depuis l'écart de force (buts marqués moins encaissés par match) et l'avantage du
    terrain."""
    supremacy = 0.6 * (home_strength - away_strength) + 0.3
    draw = max(0.12, 0.28 - 0.06 * min(abs(supremacy), 2.0))
    home_share = 1.0 / (1.0 + math.exp(-1.3 * supremacy))
    return (1 - draw) * home_share, draw, (1 - draw) * (1 - home_share)


def odds_bookmakers(
    fixture_id: int, probs: tuple[float, float, float], drift_key: object
) -> list[Item]:
    """Cotes « Match Winner » de deux bookmakers simulés, avec une marge et une petite dérive
    selon le moment du relevé (`drift_key`) : deux relevés à des jours différents diffèrent."""
    books: list[Item] = []
    for book_id, name, margin in BOOKMAKERS:
        r = rng("odds", fixture_id, book_id, drift_key)
        noisy = [max(0.02, p * (1 + r.uniform(-0.03, 0.03))) for p in probs]
        total = sum(noisy)
        values = [
            {"value": label, "odd": f"{max(1.01, 1 / (p / total * (1 + margin))):.2f}"}
            for label, p in zip(("Home", "Draw", "Away"), noisy, strict=True)
        ]
        books.append(
            {
                "id": book_id,
                "name": name,
                "bets": [{"id": 1, "name": "Match Winner", "values": values}],
            }
        )
    return books


# --- images ---------------------------------------------------------------------------


def logo_png(team_id: int, size: int = 64) -> bytes:
    """PNG uni d'une couleur tirée de l'identifiant (jamais un vrai logo)."""
    r = rng("logo", team_id)
    color = bytes((r.randint(30, 225), r.randint(30, 225), r.randint(30, 225)))
    row = b"\x00" + color * size
    raw = row * size

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
