"""Schémas Pydantic de l'API publique (source du client TypeScript généré).

Toutes les dates sont en UTC (règle 8) ; l'app les affiche dans le fuseau de l'utilisateur.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from statpulse_core.absence_reasons import AbsenceReasonCode
from statpulse_core.models.feedback import FEEDBACK_MAX_MESSAGE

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
    api_sports_id: int = Field(description="Identifiant public stable (39 = Premier League...).")
    name: str
    country: str | None
    kind: Literal["league", "cup"]


class Team(BaseModel):
    id: int
    name: str
    logo_url: str | None = Field(
        description=(
            "Chemin du logo servi par l'API (`/v1/teams/{id}/logo?v=…`, la version change avec "
            "l'image), ou null. À n'afficher que si `AppConfig.team_logos` est vrai."
        )
    )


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


class FixtureDay(BaseModel):
    """Un jour (dans le fuseau demandé) qui compte au moins un match."""

    day: date
    count: int = Field(ge=1)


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
    reason: str | None = Field(description="Motif d'origine d'API-Sports, en anglais")
    reason_code: AbsenceReasonCode | None = Field(
        default=None,
        description="Code du motif, à traduire par l'app ; nul si le motif est absent ou inconnu "
        "(afficher alors `reason`)",
    )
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
    # Apple seulement : code d'autorisation (usage unique), échangé contre un jeton de
    # rafraîchissement révoqué à la suppression du compte
    authorization_code: Annotated[str | None, Field(max_length=1024)] = None
    # obligatoires à la première connexion (création du compte)
    birth_date: date | None = None
    country: Country | None = None
    locale: Locale = "fr"


class RefreshRequest(BaseModel):
    refresh_token: Annotated[str, Field(max_length=200)]


class EmailLinkRequest(BaseModel):
    """Demande d'un lien par e-mail (suppression du compte, nouveau mot de passe)."""

    email: Annotated[str, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
    locale: Locale = "fr"


class EmailLinkAccepted(BaseModel):
    message: str


class EmailLinkConfirm(BaseModel):
    token: Annotated[str, Field(min_length=20, max_length=200)]


class PasswordReset(BaseModel):
    token: Annotated[str, Field(min_length=20, max_length=200)]
    password: Annotated[str, Field(min_length=10, max_length=128)]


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


SCREENSHOT_MAX_BASE64 = 8 * 1024 * 1024  # environ 6 Mo d'image


class FeedbackScreenshot(BaseModel):
    data: str = Field(
        min_length=1,
        max_length=SCREENSHOT_MAX_BASE64,
        description="Image PNG, JPEG ou WebP en base64 (réencodée en JPEG sans métadonnées).",
    )
    consent: Literal[True] = Field(
        description="Accord explicite de l'utilisateur pour envoyer cette capture."
    )


class FeedbackIn(BaseModel):
    message: str = Field(min_length=1, max_length=FEEDBACK_MAX_MESSAGE)
    app_version: str = Field(
        min_length=1,
        max_length=32,
        pattern=r"^[0-9A-Za-z.()+ -]+$",
        description="Version de l'app et numéro de build, ex. « 1.0.0 (12) ».",
    )
    platform: Literal["ios", "android"]
    screenshot: FeedbackScreenshot | None = Field(
        default=None, description="Capture facultative, seulement avec l'accord explicite."
    )

    @field_validator("message")
    @classmethod
    def _message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message vide")
        if "\x00" in value:
            raise ValueError("caractère nul refusé")
        return value


class FeedbackOut(BaseModel):
    id: int
    created_at: datetime
    screenshot: bool = Field(description="Une capture a été enregistrée avec le retour.")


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


class AppConfig(BaseModel):
    """Réglages d'affichage pilotés par le serveur (drapeaux), pour un pays et une plateforme."""

    official_lineups: bool = Field(
        description=(
            "Vrai seulement en mode normal quand le plan fournisseur donne les compositions "
            "officielles : l'app peut alors l'annoncer dans son en-tête."
        )
    )
    team_logos: bool = Field(
        description="Vrai si l'app peut afficher les logos des équipes (drapeau du serveur)."
    )
    launch_countries: list[Country] = Field(
        default_factory=list,
        description="Pays ouverts à l'inscription (LAUNCH_COUNTRIES) ; vide = aucun pays bloqué.",
    )


class _Reference(BaseModel):
    """Miroir strict de `data/reference/backtest_reference.json` (champ inconnu = erreur)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class BacktestPeriod(_Reference):
    start: date = Field(alias="from")
    end: date = Field(alias="to")
    seasons: list[str]


class BacktestModel(_Reference):
    id: str
    description: str
    params: dict[str, float]


class BacktestConfidence(_Reference):
    """Matchs où l'issue la plus probable atteint le seuil, et sa réussite."""

    threshold: float = Field(gt=0, lt=1, description="Seuil de probabilité (ex. 0,6).")
    definition: str
    matches: int
    hit_rate: float


class BacktestCalibrationBin(_Reference):
    bin: str = Field(description="Tranche de probabilité annoncée, ex. « 20-30 % ».")
    n: int
    predicted: float
    observed: float


class BacktestAllMatches(_Reference):
    """7 compétitions, coupes d'Europe comprises : pas de comparaison au marché."""

    matches: int
    competitions: int
    favourite_hit_rate: float
    log_loss: float
    high_confidence: BacktestConfidence
    calibration_mean_abs_error_points: float
    calibration_bins: list[BacktestCalibrationBin]


class BacktestFavouriteVsMarket(_Reference):
    model_C: float  # noqa: N815 (clé du fichier de référence)
    market_close: float


# libellés lus par l'app et le site pour la comparaison au marché : exigés, sinon erreur
MODEL_LOSS_KEY = "Combiné B + Elo recalibré"
MARKET_LOSS_KEY = "Marché (clôture)"


class BacktestLeagueWithOdds(_Reference):
    """Matchs de championnat avec cote : comparaison au marché (le marché reste plus précis)."""

    matches: int
    log_loss: dict[str, float] = Field(
        description=(
            "Log loss 1N2 par modèle, libellés en français ; contient toujours "
            f"« {MODEL_LOSS_KEY} » et « {MARKET_LOSS_KEY} »."
        )
    )
    favourite_hit_rate: BacktestFavouriteVsMarket

    @field_validator("log_loss")
    @classmethod
    def _compared_keys(cls, value: dict[str, float]) -> dict[str, float]:
        missing = {MODEL_LOSS_KEY, MARKET_LOSS_KEY} - set(value)
        if missing:
            raise ValueError(f"log loss sans {sorted(missing)}")
        return value


class BacktestCompetition(_Reference):
    competition: str = Field(description="Nom français de la compétition.")
    matches: int
    favourite_hit_rate: float
    log_loss: float
    market_close_log_loss: float | None = Field(
        default=None, description="Absent pour les coupes d'Europe (pas de cotes dans la source)."
    )


class BacktestClv(_Reference):
    edge_threshold: float
    selections: int
    mean_clv: float
    simulated_roi: float


class BacktestValueBets(_Reference):
    result: str
    clv_by_threshold: list[BacktestClv]


class Backtest(_Reference):
    """Backtest du prototype, servi tel quel depuis le fichier de référence."""

    label: str
    generated_at: date
    period: BacktestPeriod
    method: str
    model: BacktestModel
    all_matches: BacktestAllMatches
    league_matches_with_odds: BacktestLeagueWithOdds
    by_competition: list[BacktestCompetition]
    value_bets_test: BacktestValueBets
    notes: list[str]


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


class LedgerChainEntry(BaseModel):
    """Ligne du journal telle qu'elle est hachée : de quoi recalculer `hash` hors de StatPulse,
    `sha256(JSON canonique {seq, entry_type, prediction_id, references_seq, reason, payload,
    created_at} + prev_hash)`, `created_at` écrit en UTC avec microsecondes et suffixe Z."""

    seq: int
    entry_type: Literal["publish", "cancel", "supersede"]
    prediction_id: int | None
    references_seq: int | None
    reason: str | None
    payload: dict[str, Any]
    created_at: str = Field(
        description="Horodatage canonique haché, ex. 2025-01-14T19:00:00.000000Z"
    )
    prev_hash: str
    hash: str


class LedgerDayEntries(BaseModel):
    """Lignes scellées d'un jour : de `first_seq` (après le jour scellé précédent) à `last_seq`."""

    day: date
    chain: Literal["production", "demo"]
    genesis_hash: str = Field(description="prev_hash de la toute première ligne de la chaîne.")
    first_seq: int
    last_seq: int
    last_hash: str
    entries: list[LedgerChainEntry]
    next_after_seq: int | None = Field(
        description="Page suivante : repasser cette valeur dans `after_seq` (absent = fini)."
    )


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
