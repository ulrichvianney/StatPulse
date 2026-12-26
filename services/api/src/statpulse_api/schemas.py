"""Schémas Pydantic de l'API publique (source du client TypeScript généré).

Toutes les dates sont en UTC (règle 8) ; l'app les affiche dans le fuseau de l'utilisateur.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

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
    """Résumé du pronostic. Sans droit VIP et hors « découverte » : `locked`, sans 1N2."""

    probabilities: Probabilities | None = None
    confidence: Confidence | None = None
    status: Literal["provisional", "final"]
    published_at: datetime
    access: Access = Field(
        description=(
            "`discovery` : pronostic complet visible gratuitement (2 matchs par jour) ; "
            "`vip` : abonnés."
        )
    )
    locked: bool = Field(
        default=False, description="Contenu réservé aux abonnés VIP pour ce lecteur."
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
    """Dernier pronostic publié dans le journal (jamais un calcul à la volée).

    Les champs facultatifs sont réservés aux abonnés VIP : ils sont absents de la réponse pour
    un lecteur sans droit actif, sauf sur les 2 matchs « découverte » du jour (complets).
    """

    fixture_id: int
    status: Literal["provisional", "final"]
    published_at: datetime
    as_of: datetime
    model_version: str
    ledger_seq: int
    ledger_hash: str
    replay: bool = Field(description="Rejeu d'un match passé : hors track record.")
    access: Access
    locked: bool = False
    confidence_rule: str
    probabilities: Probabilities | None = None
    confidence: Confidence | None = None
    double_chance: dict[Literal["home_or_draw", "draw_or_away", "home_or_away"], float] | None = (
        None
    )
    over_25: float | None = None
    under_25: float | None = None
    btts: float | None = None
    most_likely_score: MostLikelyScore | None = None
    expected_goals: dict[Literal["home", "away"], float] | None = None
    data_quality: dict[str, Any] | None = None
    factors: list[Factor] | None = None


# --------------------------------------------------------------------------- comptes

Country = Annotated[str, Field(pattern=r"^[A-Z]{2}$", description="Pays ISO 3166-1 alpha-2")]
Locale = Literal["fr", "en"]


class RegisterRequest(BaseModel):
    email: Annotated[str, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
    password: Annotated[str, Field(min_length=10, max_length=128)]
    birth_date: date = Field(description="Déclarative, non conservée : sert au contrôle 18+.")
    country: Country
    locale: Locale = "fr"


class LoginRequest(BaseModel):
    email: Annotated[str, Field(max_length=254)]
    password: Annotated[str, Field(max_length=128)]


class SocialLoginRequest(BaseModel):
    id_token: Annotated[str, Field(max_length=8192)]
    # obligatoires à la première connexion (création du compte)
    birth_date: date | None = None
    country: Country | None = None
    locale: Locale = "fr"


class RefreshRequest(BaseModel):
    refresh_token: Annotated[str, Field(max_length=200)]


class Tokens(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Durée de validité du jeton d'accès, en secondes.")
    refresh_token: str


class EntitlementOut(BaseModel):
    entitlement: str
    expires_at: datetime | None
    active: bool


class Me(BaseModel):
    id: str
    email: str | None
    country: str
    locale: str
    created_at: datetime
    providers: list[Literal["password", "apple", "google"]]
    vip: bool
    entitlements: list[EntitlementOut]


class DeviceIn(BaseModel):
    expo_token: str = Field(min_length=10, max_length=255, description="Jeton Expo Push.")
    platform: Literal["ios", "android"]
    locale: Literal["fr", "en"]
    timezone: str = Field(min_length=1, max_length=64, description="Fuseau IANA (Europe/Paris).")


class DeviceRef(BaseModel):
    expo_token: str = Field(min_length=10, max_length=255)


class DeviceOut(BaseModel):
    expo_token: str
    platform: Literal["ios", "android"]
    locale: Literal["fr", "en"]
    timezone: str
    updated_at: datetime


class NotificationPreferences(BaseModel):
    followed_updates: bool = Field(
        description="Alerte quand l'analyse d'un match suivi est recalculée avant le coup d'envoi."
    )
    new_predictions: bool = Field(description="Alerte quand les analyses du lendemain paraissent.")


class Follows(BaseModel):
    fixture_ids: list[int]


class ResponsibleGamingIn(BaseModel):
    daily_notification_cap: int = Field(
        ge=0, le=10, description="Notifications au plus par 24 h glissantes (0 : aucune)."
    )
    paused_until: datetime | None = Field(
        default=None,
        description="Pause jusqu'à cette date (UTC) : aucune notification. Ne peut qu'être "
        "prolongée tant qu'elle est en cours.",
    )


class ResponsibleGamingOut(BaseModel):
    daily_notification_cap: int
    paused_until: datetime | None
    paused: bool = Field(description="Une pause est en cours (heure réelle du serveur).")


class WebhookAck(BaseModel):
    status: Literal["applied", "ignored", "stale", "duplicate"]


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


class BacktestCalibrationBin(BaseModel):
    range: tuple[float, float]
    mean_predicted: float
    observed_rate: float


class BacktestCompetition(BaseModel):
    api_sports_id: int
    name_fr: str
    name_en: str
    favourite_win_rate: float


class BacktestHighConfidence(BaseModel):
    threshold: float = Field(description="Probabilité du favori à partir de laquelle on compte.")
    matches: int
    favourite_win_rate: float


class BacktestMarket(BaseModel):
    """Mêmes matchs (cote de clôture connue) : le marché reste plus précis que le modèle."""

    market_favourite_win_rate: float
    model_favourite_win_rate: float


class Backtest(BaseModel):
    kind: Literal["backtest"] = "backtest"
    source: str
    period: str
    matches: int = Field(description="Matchs de championnat de la log loss.")
    log_loss_1x2: dict[str, float]
    calibration_gap_points: float
    all_matches: int = Field(description="Matchs des 7 compétitions, coupes comprises.")
    favourite_win_rate: float
    high_confidence: BacktestHighConfidence
    calibration: list[BacktestCalibrationBin]
    by_competition: list[BacktestCompetition]
    market: BacktestMarket
    note_fr: str
    note_en: str


class ExternalPublication(BaseModel):
    """Copie publique du hash du jour, hors de notre base (dépôt `statpulse-ledger`)."""

    url: str
    commit_sha: str | None
    published_at: datetime


class LedgerDay(BaseModel):
    day: date
    sealed: bool
    last_seq: int | None
    last_hash: str | None
    entries: int
    published: ExternalPublication | None = None


class LedgerDays(BaseModel):
    """Derniers jours scellés, du plus récent au plus ancien."""

    days: list[LedgerDay]
    repository: str | None = Field(
        description="Dépôt public des hashes (chaîne de production seulement)."
    )


class Envelope[T](BaseModel):
    meta: Meta
    data: T


class PagedEnvelope[T](BaseModel):
    meta: Meta
    page: Page
    data: list[T]
