"""Conversion des enregistrements du moteur en tableaux pandas (usage interne)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from statpulse_engine.contracts import HistoricalMatch, TeamAbsences, UpcomingFixture

NAN = float("nan")


def to_naive_utc(value: datetime) -> pd.Timestamp:
    """Horodatage UTC sans fuseau (règle 8 : tout est en UTC ; un datetime naïf est supposé UTC)."""
    ts = pd.Timestamp(value)
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC").tz_localize(None)
    return ts


def _absence_columns(side: str, absences: TeamAbsences | None) -> dict[str, float]:
    a = absences
    return {
        f"{side}_miss": a.missing if a else NAN,
        f"{side}_quest": a.questionable if a else NAN,
        f"{side}_abs_gk": a.weighted_gk if a else NAN,
        f"{side}_abs_def": a.weighted_def if a else NAN,
        f"{side}_abs_mid": a.weighted_mid if a else NAN,
        f"{side}_abs_att": a.weighted_att if a else NAN,
        f"{side}_abs_ga": a.weighted_ga if a else NAN,
    }


def _row(m: HistoricalMatch | UpcomingFixture) -> dict[str, Any]:
    hg, ag, hst, ast = 0, 0, NAN, NAN  # un match à venir n'a ni score ni tirs
    if isinstance(m, HistoricalMatch):
        hg, ag = m.home_goals, m.away_goals
        hst = NAN if m.home_sot is None else m.home_sot
        ast = NAN if m.away_sot is None else m.away_sot
    row: dict[str, Any] = {
        "match_id": m.match_id,
        "date": to_naive_utc(m.kickoff),
        "comp": m.competition,
        "season": m.season,
        "home": m.home,
        "away": m.away,
        "hg": hg,
        "ag": ag,
        "hst": hst,
        "ast": ast,
        "neutral": bool(m.neutral),
        "domestic": bool(m.domestic),
        "played": isinstance(m, HistoricalMatch),
    }
    row.update(_absence_columns("home", m.home_absences))
    row.update(_absence_columns("away", m.away_absences))
    return row


def build_frame(
    history: Sequence[HistoricalMatch], fixtures: Sequence[UpcomingFixture] = ()
) -> Any:
    """Tableau « historique puis matchs à venir » ; l'historique est trié par date puis id."""
    hist = sorted(history, key=lambda m: (to_naive_utc(m.kickoff), m.match_id))
    rows = [_row(m) for m in hist] + [_row(f) for f in fixtures]
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    for c in ("hg", "ag"):
        df[c] = df[c].astype(int)
    for c in ("hst", "ast"):
        df[c] = df[c].astype(float)
    df["neutral"] = df["neutral"].astype(bool)
    df["domestic"] = df["domestic"].astype(bool)
    return df.reset_index(drop=True)


def result_label(df: Any) -> Any:
    return np.where(df.hg > df.ag, "H", np.where(df.hg == df.ag, "D", "A"))
