"""Outils de test : jeu synthétique figé et chargement du prototype."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pandas as pd

from statpulse_engine import HistoricalMatch, TeamAbsences, UpcomingFixture

FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[4]
PROTOTYPE = REPO / "research" / "prototype-football"
ABSENCE_KEYS = ("missing", "questionable", "gk", "def", "mid", "att", "ga")


def _absences(row: dict[str, str], side: str) -> TeamAbsences | None:
    if row[f"{side}_missing"] == "":
        return None
    v = {k: float(row[f"{side}_{k}"]) for k in ABSENCE_KEYS}
    return TeamAbsences(
        v["missing"], v["questionable"], v["gk"], v["def"], v["mid"], v["att"], v["ga"]
    )


def _sot(value: str) -> float | None:
    return None if value == "" else float(value)


@dataclass
class Synthetic:
    rows: list[dict[str, str]]

    def _kickoff(self, row: dict[str, str]) -> datetime:
        return datetime.fromisoformat(row["kickoff"])

    def history(self, as_of: datetime) -> list[HistoricalMatch]:
        return [self.match(r) for r in self.rows if self._kickoff(r) < as_of]

    def match(self, r: dict[str, str]) -> HistoricalMatch:
        return HistoricalMatch(
            match_id=int(r["match_id"]),
            kickoff=self._kickoff(r),
            competition=r["competition"],
            season=r["season"],
            home=r["home"],
            away=r["away"],
            home_goals=int(r["home_goals"]),
            away_goals=int(r["away_goals"]),
            home_sot=_sot(r["home_sot"]),
            away_sot=_sot(r["away_sot"]),
            neutral=bool(int(r["neutral"])),
            domestic=bool(int(r["domestic"])),
            home_absences=_absences(r, "home"),
            away_absences=_absences(r, "away"),
        )

    def fixtures(self, as_of: datetime, days: int = 7) -> list[UpcomingFixture]:
        end = as_of + timedelta(days=days)
        out = []
        for r in self.rows:
            if as_of <= self._kickoff(r) < end:
                m = self.match(r)
                out.append(
                    UpcomingFixture(
                        match_id=m.match_id,
                        kickoff=m.kickoff,
                        competition=m.competition,
                        season=m.season,
                        home=m.home,
                        away=m.away,
                        neutral=m.neutral,
                        domestic=m.domestic,
                        home_absences=m.home_absences,
                        away_absences=m.away_absences,
                    )
                )
        return out

    def prototype_frame(self) -> Any:
        """Le même jeu, au format du prototype (colonnes `date`, `comp`, `hg`, `home_miss`…)."""
        names = {
            "missing": "miss",
            "questionable": "quest",
            "gk": "abs_gk",
            "def": "abs_def",
            "mid": "abs_mid",
            "att": "abs_att",
            "ga": "abs_ga",
        }
        recs = []
        for r in self.rows:
            rec: dict[str, Any] = {
                "match_id": int(r["match_id"]),
                "date": pd.Timestamp(self._kickoff(r)),
                "comp": r["competition"],
                "season": r["season"],
                "home": r["home"],
                "away": r["away"],
                "hg": int(r["home_goals"]),
                "ag": int(r["away_goals"]),
                "hst": np.nan if r["home_sot"] == "" else float(r["home_sot"]),
                "ast": np.nan if r["away_sot"] == "" else float(r["away_sot"]),
                "neutral": bool(int(r["neutral"])),
                "domestic": bool(int(r["domestic"])),
            }
            for side in ("home", "away"):
                for k, proto in names.items():
                    v = r[f"{side}_{k}"]
                    rec[f"{side}_{proto}"] = np.nan if v == "" else float(v)
            recs.append(rec)
        return pd.DataFrame(recs)


@dataclass
class Prototype:
    """Modules du prototype importés depuis `research/prototype-football/`."""

    model: ModuleType
    model_abs: ModuleType
    player_weights: ModuleType
