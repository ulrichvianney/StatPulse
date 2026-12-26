"""Schémas Pydantic de l'API publique (source du client TypeScript généré).

Toutes les dates sont en UTC (règle 8) ; l'app les affiche dans le fuseau de l'utilisateur.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Mode = Literal["normal", "demo"]
Confidence = Literal["low", "medium", "high"]
Access = Literal["discovery", "vip"]


class Meta(BaseModel):
    mode: Mode = Field(description="`demo` : données rejouées, à signaler par un bandeau.")
    now: datetime = Field(description="Heure de l'application (simulée en mode démo).")


class Page(BaseModel):
    offset: int
    limit: int
    total: int
    next_offset: int | None


class Competition(BaseModel):
    id: int
    name: str
    country: str | None
    kind: Literal["league", "cup"]


class Team(BaseModel):
    id: int
    name: str


class Score(BaseModel):
    """Score à 90 minutes."""

    home: int
    away: int


class Probabilities(BaseModel):
    home: float
    draw: float
    away: float


class PredictionSummary(BaseModel):
    probabilities: Probabilities
    confidence: Confidence
    status: Literal["provisional", "final"]
    published_at: datetime
    access: Access = Field(
        description="`discovery` : 1N2 visible gratuitement (2 matchs par jour) ; `vip` : abonnés."
    )


class FixtureSummary(BaseModel):
    id: int
    kickoff_at: datetime
    status: str = Field(description="NS, LIVE, FT, AET, PEN, PST... (vu à l'heure de l'app)")
    competition: Competition
    home: Team
    away: Team
    score: Score | None
    prediction: PredictionSummary | None


class FormItem(BaseModel):
    fixture_id: int
    kickoff_at: datetime
    opponent: Team
    venue: Literal["home", "away"]
    goals_for: int
    goals_against: int
    result: Literal["W", "D", "L"]


class AbsenceItem(BaseModel):
    player_id: int
    player: str
    type: str = Field(description="Missing Fixture (absent) ou Questionable (incertain)")
    reason: str | None
    availability: Literal["observed", "estimated"]


class SideDetail(BaseModel):
    form: list[FormItem]
    absences: list[AbsenceItem]


class FixtureDetail(FixtureSummary):
    round: str | None
    home_detail: SideDetail
    away_detail: SideDetail


class FactorPlayer(BaseModel):
    player_id: int
    label_fr: str
    label_en: str
    points: float


class Factor(BaseModel):
    factor: str
    label_fr: str
    label_en: str
    points: float = Field(description="Points de probabilité de victoire à domicile.")
    players: list[FactorPlayer] = Field(default_factory=list)


class MostLikelyScore(BaseModel):
    home: int
    away: int
    probability: float


class Prediction(BaseModel):
    """Dernier pronostic publié dans le journal (jamais un calcul à la volée)."""

    fixture_id: int
    status: Literal["provisional", "final"]
    published_at: datetime
    as_of: datetime
    model_version: str
    ledger_seq: int
    ledger_hash: str
    replay: bool = Field(description="Rejeu d'un match passé : hors track record.")
    access: Access
    confidence: Confidence
    confidence_rule: str
    probabilities: Probabilities
    double_chance: dict[Literal["home_or_draw", "draw_or_away", "home_or_away"], float]
    over_25: float
    under_25: float
    btts: float
    most_likely_score: MostLikelyScore
    expected_goals: dict[Literal["home", "away"], float]
    data_quality: dict[str, Any]
    factors: list[Factor]


class CalibrationBucket(BaseModel):
    range: tuple[float, float]
    count: int
    mean_predicted: float
    observed_rate: float


class CompetitionRecord(BaseModel):
    competition_id: int
    competition: str | None
    settled: int
    favourite_win_rate: float | None
    log_loss: float | None
    brier: float | None


class TrackRecord(BaseModel):
    kind: Literal["live"] = "live"
    settled: int
    min_settled: int = Field(description="Seuil de matchs réglés pour des chiffres significatifs.")
    enough_data: bool
    favourite_win_rate: float | None
    log_loss: float | None
    brier: float | None
    calibration: list[CalibrationBucket]
    by_competition: list[CompetitionRecord]
    replays_excluded: int


class Backtest(BaseModel):
    kind: Literal["backtest"] = "backtest"
    source: str
    period: str
    matches: int
    log_loss_1x2: dict[str, float]
    calibration_gap_points: float
    note_fr: str
    note_en: str


class LedgerDay(BaseModel):
    day: date
    sealed: bool
    last_seq: int | None
    last_hash: str | None
    entries: int


class Envelope[T](BaseModel):
    meta: Meta
    data: T


class PagedEnvelope[T](BaseModel):
    meta: Meta
    page: Page
    data: list[T]
