"""Modèles SQLAlchemy. Toutes les dates sont stockées en UTC (règle 8)."""

from statpulse_core.models.base import ANY, Base, utcnow
from statpulse_core.models.features import FeatureSnapshot, TeamMatchStat
from statpulse_core.models.market import OddsSnapshot
from statpulse_core.models.matches import (
    Absence,
    Fixture,
    FixtureResult,
    Lineup,
    PlayerMatchStat,
    PlayerSeasonStat,
)
from statpulse_core.models.ops import (
    FeatureFlag,
    JobRun,
    ProviderQuota,
    RawPayload,
    UnmatchedEntity,
)
from statpulse_core.models.reference import (
    Competition,
    Player,
    PlayerAlias,
    Season,
    Team,
    TeamAlias,
)

__all__ = [
    "ANY",
    "Absence",
    "Base",
    "Competition",
    "FeatureFlag",
    "FeatureSnapshot",
    "Fixture",
    "FixtureResult",
    "JobRun",
    "Lineup",
    "OddsSnapshot",
    "Player",
    "PlayerAlias",
    "PlayerMatchStat",
    "PlayerSeasonStat",
    "ProviderQuota",
    "RawPayload",
    "Season",
    "Team",
    "TeamAlias",
    "TeamMatchStat",
    "UnmatchedEntity",
    "utcnow",
]
