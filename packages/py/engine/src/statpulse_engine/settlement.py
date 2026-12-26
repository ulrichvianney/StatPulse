"""Règlement des pronostics publiés et métriques du track record.

Un match est réglé 3 h après son coup d'envoi, sur le score à 90 minutes, à partir de la ligne
« vivante » du journal (dernier `publish`/`supersede` ni annulé ni remplacé). Le règlement est
écrit une fois (`prediction_settlements`, ajout seul) : deux exécutions = un seul effet.

Le track record ne compte que les lignes publiées en temps réel : les rejeux (`replay`) sont
réglés pour l'audit mais exclus des métriques.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from statpulse_core import clock
from statpulse_core.models import (
    Competition,
    Fixture,
    FixtureResult,
    LedgerEntry,
    Prediction,
    PredictionSettlement,
)

SETTLE_DELAY = timedelta(hours=3)
FINISHED = ("FT", "AET", "PEN")
MIN_SETTLED_FOR_TRACK_RECORD = 200
OUTCOMES = ("H", "D", "A")


def outcome_of(home: int, away: int) -> str:
    return "H" if home > away else "D" if home == away else "A"


def scores(p: tuple[float, float, float], outcome: str) -> tuple[float, float, bool]:
    """Log loss, Brier (somme sur les 3 issues) et favori gagnant."""
    i = OUTCOMES.index(outcome)
    log_loss = -math.log(max(p[i], 1e-15))
    brier = sum((p[k] - (1.0 if k == i else 0.0)) ** 2 for k in range(3))
    favourite = max(range(3), key=lambda k: p[k])
    return log_loss, brier, favourite == i


async def settle_due(session: AsyncSession, now: datetime | None = None) -> int:
    """Règle tous les matchs terminés depuis au moins 3 h ; renvoie le nombre de règlements."""
    now = now or clock.now()
    later = aliased(LedgerEntry)
    stmt = (
        select(LedgerEntry, Prediction, Fixture, FixtureResult)
        .join(Prediction, Prediction.id == LedgerEntry.prediction_id)
        .join(Fixture, Fixture.id == Prediction.fixture_id)
        .join(FixtureResult, FixtureResult.fixture_id == Fixture.id)
        .where(
            LedgerEntry.entry_type.in_(("publish", "supersede")),
            ~exists().where(later.references_seq == LedgerEntry.seq),
            ~exists().where(PredictionSettlement.ledger_seq == LedgerEntry.seq),
            Fixture.kickoff_at + SETTLE_DELAY <= now,
            Fixture.status.in_(FINISHED),
            FixtureResult.ft_home.is_not(None),
            FixtureResult.ft_away.is_not(None),
        )
        .order_by(LedgerEntry.seq)
    )
    settled = 0
    for entry, prediction, fixture, result in (await session.execute(stmt)).all():
        assert result.ft_home is not None and result.ft_away is not None
        outcome = outcome_of(result.ft_home, result.ft_away)
        p = (prediction.p_home, prediction.p_draw, prediction.p_away)
        log_loss, brier, favourite_won = scores(p, outcome)
        session.add(
            PredictionSettlement(
                prediction_id=prediction.id,
                ledger_seq=entry.seq,
                fixture_id=fixture.id,
                competition_id=fixture.competition_id,
                outcome=outcome,
                p_home=p[0],
                p_draw=p[1],
                p_away=p[2],
                log_loss=log_loss,
                brier=brier,
                favourite_won=favourite_won,
                # un rejeu, ou une ligne écrite après le coup d'envoi, ne compte jamais
                replay=bool(entry.payload.get("replay")) or entry.created_at >= fixture.kickoff_at,
                settled_at=now,
            )
        )
        settled += 1
    await session.flush()
    return settled


@dataclass
class Bucket:
    count: int = 0
    mean_predicted: float = 0.0
    observed_rate: float = 0.0


@dataclass
class TrackRecord:
    settled: int
    enough_data: bool
    favourite_win_rate: float | None
    log_loss: float | None
    brier: float | None
    calibration: list[dict[str, Any]] = field(default_factory=list)
    by_competition: list[dict[str, Any]] = field(default_factory=list)
    replays_excluded: int = 0


def _summary(rows: list[PredictionSettlement]) -> dict[str, Any]:
    n = len(rows)
    if not n:
        return {"settled": 0, "favourite_win_rate": None, "log_loss": None, "brier": None}
    return {
        "settled": n,
        "favourite_win_rate": sum(r.favourite_won for r in rows) / n,
        "log_loss": sum(r.log_loss for r in rows) / n,
        "brier": sum(r.brier for r in rows) / n,
    }


async def track_record(session: AsyncSession, until: datetime | None = None) -> TrackRecord:
    """Métriques sur les seuls pronostics publiés en temps réel et réglés (avant `until`)."""
    stmt = select(PredictionSettlement)
    if until is not None:
        stmt = stmt.where(PredictionSettlement.settled_at <= until)
    rows = list((await session.execute(stmt)).scalars())
    live = [r for r in rows if not r.replay]
    total = _summary(live)
    # calibration : chaque issue de chaque match, par tranche de 10 points de probabilité
    bins: dict[int, list[tuple[float, bool]]] = defaultdict(list)
    for r in live:
        for k, p in enumerate((r.p_home, r.p_draw, r.p_away)):
            bins[min(int(p * 10), 9)].append((p, r.outcome == OUTCOMES[k]))
    calibration = [
        {
            "range": [b / 10, (b + 1) / 10],
            "count": len(v),
            "mean_predicted": sum(p for p, _ in v) / len(v),
            "observed_rate": sum(hit for _, hit in v) / len(v),
        }
        for b, v in sorted(bins.items())
    ]
    names = dict((await session.execute(select(Competition.id, Competition.name))).all())
    per: dict[int, list[PredictionSettlement]] = defaultdict(list)
    for r in live:
        per[r.competition_id].append(r)
    by_competition = [
        {"competition_id": cid, "competition": names.get(cid), **_summary(v)}
        for cid, v in sorted(per.items())
    ]
    return TrackRecord(
        settled=total["settled"],
        enough_data=total["settled"] >= MIN_SETTLED_FOR_TRACK_RECORD,
        favourite_win_rate=total["favourite_win_rate"],
        log_loss=total["log_loss"],
        brier=total["brier"],
        calibration=calibration,
        by_competition=by_competition,
        replays_excluded=len(rows) - len(live),
    )
