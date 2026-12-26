"""Types d'entrée et de sortie du moteur (aucun pandas dans l'interface publique)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

Confidence = Literal["low", "medium", "high"]
GoalModelName = Literal["A", "B"]


@dataclass(frozen=True)
class TeamAbsences:
    """Absences connues d'une équipe pour un match (None = pas de donnée, 0 = aucun absent).

    `missing` / `questionable` : nombre de joueurs absents confirmés / incertains.
    `weighted_*` : somme des parts de temps de jeu (saison N-1) des absents par poste, les
    incertains comptant pour moitié ; `weighted_ga` : part des buts + passes de l'équipe.
    """

    missing: float
    questionable: float
    weighted_gk: float
    weighted_def: float
    weighted_mid: float
    weighted_att: float
    weighted_ga: float


@dataclass(frozen=True)
class HistoricalMatch:
    """Un match terminé, connu avant `as_of` (scores à 90 minutes)."""

    match_id: int
    kickoff: datetime  # UTC
    competition: str
    season: str
    home: str  # clé interne de l'équipe
    away: str
    home_goals: int
    away_goals: int
    home_sot: float | None = None  # tirs cadrés (None = non disponibles)
    away_sot: float | None = None
    neutral: bool = False
    domestic: bool = True  # championnat (True) ou coupe d'Europe (False)
    home_absences: TeamAbsences | None = None
    away_absences: TeamAbsences | None = None


@dataclass(frozen=True)
class UpcomingFixture:
    """Un match à pronostiquer."""

    match_id: int
    kickoff: datetime  # UTC
    competition: str
    season: str
    home: str
    away: str
    neutral: bool = False
    domestic: bool = True
    home_absences: TeamAbsences | None = None
    away_absences: TeamAbsences | None = None
    # compositions officielles connues à as_of (None = information non collectée)
    lineups_known: bool | None = None
    # provenance des absences : observed (vues avant le match) | estimated (rejeu) | None
    home_absences_availability: str | None = None
    away_absences_availability: str | None = None


@dataclass(frozen=True)
class DataQuality:
    """Ce que le moteur a réellement pu utiliser pour ce match."""

    goal_model: GoalModelName  # B normalement ; A si les tirs cadrés manquent
    sot_matches_home: int
    sot_matches_away: int
    history_matches_home: int  # matchs dans la fenêtre d'entraînement
    history_matches_away: int
    unknown_teams: tuple[str, ...]  # équipes absentes de la fenêtre d'entraînement
    elo_map_fallback: bool  # conversion Elo calée hors de la fenêtre prévue
    absences_known_home: bool
    absences_known_away: bool
    notes: tuple[str, ...] = ()
    # entrées de la règle de confiance v2 (voir confidence.py)
    seasons_home: int = 0  # saisons distinctes de l'équipe dans l'historique
    seasons_away: int = 0
    in_previous_season_home: bool | None = None  # None : sans objet (coupe d'Europe)
    in_previous_season_away: bool | None = None
    elo_map_matches: int = 0  # matchs utilisés pour caler la conversion Elo -> 1N2
    minutes_to_kickoff: float | None = None
    lineups_known: bool | None = None
    absences_availability_home: str | None = None  # observed | estimated | None
    absences_availability_away: str | None = None
    confidence_caps: tuple[str, ...] = ()


@dataclass(frozen=True)
class MatchPrediction:
    match_id: int
    as_of: datetime
    model_version: str
    config_hash: str
    # 1N2 combiné (modèle C)
    p_home: float
    p_draw: float
    p_away: float
    # double chance, dérivée du 1N2
    p_home_or_draw: float
    p_draw_or_away: float
    p_home_or_away: float
    # marchés issus de la matrice de scores du modèle de buts utilisé
    p_over_25: float
    p_under_25: float
    p_btts: float
    most_likely_score: tuple[int, int]
    most_likely_score_p: float
    expected_goals_home: float
    expected_goals_away: float
    confidence: Confidence
    data_quality: DataQuality
    # probabilités des composants, pour l'audit et les explications
    components: dict[str, tuple[float, float, float]] = field(default_factory=dict)
