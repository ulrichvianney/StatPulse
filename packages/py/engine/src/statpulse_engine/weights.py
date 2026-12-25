"""Importance des joueurs (saison N-1) et absences pondérées (portage de `player_weights.py`).

Pour un match de la saison N, chaque absent confirmé pèse selon ce qu'il représentait pour
son équipe en saison N-1 (aucune donnée de la saison en cours : pas de fuite) :

- `abs_gk`, `abs_def`, `abs_mid`, `abs_att` : somme des parts de temps de jeu des absents, par
  poste (1,0 = un joueur qui avait joué toutes les minutes de son équipe) ;
- `abs_ga` : part des buts + passes décisives de l'équipe que représentaient les absents.

Les joueurs incertains comptent pour moitié.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import pandas as pd

GROUP = {"Goalkeeper": "gk", "Defender": "def", "Midfielder": "mid", "Attacker": "att"}
MISSING = "Missing Fixture"
QUESTIONABLE = "Questionable"
ABSENCE_WEIGHT = {MISSING: 1.0, QUESTIONABLE: 0.5}


@dataclass(frozen=True)
class SeasonStatRow:
    """Statistiques d'un joueur sur une saison de championnat, pour une équipe."""

    season_year: int
    player_id: int
    team_id: int
    position: str | None
    minutes: int
    goals: int
    assists: int


@dataclass(frozen=True)
class PlayerImportance:
    position_group: str | None  # gk | def | mid | att | None si poste inconnu
    min_share: float
    ga_share: float


def player_importance(rows: Iterable[SeasonStatRow]) -> dict[tuple[int, int], PlayerImportance]:
    """Importance par (année de saison, joueur) ; mêmes calculs que `player_season_stats`."""
    data = [
        {
            "season": r.season_year,
            "pid": r.player_id,
            "team": r.team_id,
            "pos": r.position,
            "minutes": r.minutes or 0,
            "goals": r.goals or 0,
            "assists": r.assists or 0,
        }
        for r in rows
    ]
    if not data:
        return {}
    df = pd.DataFrame(data).drop_duplicates(["season", "pid", "team"])
    # parts au sein de l'équipe
    df["min_share"] = df.minutes / df.groupby(["season", "team"]).minutes.transform("max").clip(
        lower=1
    )
    ga = df.goals + df.assists
    df["ga_share"] = ga / ga.groupby([df.season, df.team]).transform("sum").clip(lower=1)
    # un joueur passé par 2 équipes : parts cumulées, poste principal
    agg = (
        df.sort_values("minutes")
        .groupby(["season", "pid"])
        .agg(
            pos=("pos", "last"),
            min_share=("min_share", "sum"),
            ga_share=("ga_share", "sum"),
            minutes=("minutes", "sum"),
        )
    )
    agg["min_share"] = agg.min_share.clip(upper=1.0)
    out: dict[tuple[int, int], PlayerImportance] = {}
    for (season, pid), row in agg.iterrows():
        out[(int(season), int(pid))] = PlayerImportance(
            GROUP.get(row.pos), float(row.min_share), float(row.ga_share)
        )
    return out


def weighted_absences(
    season_year: int,
    absentees: Iterable[tuple[int, str]],
    importance: dict[tuple[int, int], PlayerImportance],
) -> dict[str, float]:
    """Variables `abs_*` d'une équipe pour un match de la saison `season_year`.

    `absentees` : couples (joueur, type d'absence). Les types autres que « Missing Fixture » et
    « Questionable » sont ignorés ; un joueur sans statistiques N-1 compte dans le nombre
    d'absents mais pas dans les variables pondérées.
    """
    tot: dict[str, Any] = dict.fromkeys(("abs_gk", "abs_def", "abs_mid", "abs_att", "abs_ga"), 0.0)
    for pid, kind in absentees:
        w = ABSENCE_WEIGHT.get(kind)
        imp = importance.get((season_year - 1, pid))
        if w is None or imp is None:
            continue
        if imp.position_group:
            tot[f"abs_{imp.position_group}"] += w * imp.min_share
        tot["abs_ga"] += w * imp.ga_share
    return {k: float(v) for k, v in tot.items()}
