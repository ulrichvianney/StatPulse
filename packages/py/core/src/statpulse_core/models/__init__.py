"""Modèles SQLAlchemy. Toutes les dates sont stockées en UTC (règle 8)."""

from statpulse_core.models.accounts import (
    AuthIdentity,
    EmailToken,
    Entitlement,
    RefreshToken,
    RevenueCatEvent,
    User,
)
from statpulse_core.models.admin import (
    ADMIN_ROLES,
    AccountDeletion,
    AdminSession,
    AdminUser,
    AuditLog,
)
from statpulse_core.models.base import ANY, Base, utcnow
from statpulse_core.models.features import FeatureSnapshot, TeamMatchStat
from statpulse_core.models.feedback import Feedback
from statpulse_core.models.ledger import (
    GENESIS_HASH,
    DemoClockState,
    LedgerDailyHash,
    LedgerEntry,
    LedgerPublication,
    ModelVersion,
    Prediction,
    PredictionSettlement,
)
from statpulse_core.models.market import OddsSnapshot
from statpulse_core.models.matches import (
    Absence,
    Fixture,
    FixtureDetail,
    FixtureResult,
    Lineup,
    PlayerMatchStat,
    PlayerSeasonStat,
)
from statpulse_core.models.notifications import (
    Device,
    FollowedFixture,
    Notification,
    NotificationPreference,
    ResponsibleGaming,
)
from statpulse_core.models.ops import (
    FeatureFlag,
    JobRun,
    ProviderQuota,
    RawPayload,
    ServerRole,
    UnmatchedEntity,
)
from statpulse_core.models.reference import (
    Competition,
    Player,
    PlayerAlias,
    Season,
    Team,
    TeamAlias,
    TeamLogo,
)

__all__ = [
    "ADMIN_ROLES",
    "AccountDeletion",
    "AdminSession",
    "AdminUser",
    "AuditLog",
    "Device",
    "FollowedFixture",
    "Notification",
    "NotificationPreference",
    "ResponsibleGaming",
    "ANY",
    "Absence",
    "AuthIdentity",
    "EmailToken",
    "Entitlement",
    "RefreshToken",
    "RevenueCatEvent",
    "User",
    "Base",
    "Competition",
    "GENESIS_HASH",
    "DemoClockState",
    "PredictionSettlement",
    "FeatureFlag",
    "FeatureSnapshot",
    "Feedback",
    "Fixture",
    "FixtureDetail",
    "FixtureResult",
    "JobRun",
    "LedgerDailyHash",
    "LedgerEntry",
    "LedgerPublication",
    "Lineup",
    "ModelVersion",
    "OddsSnapshot",
    "Player",
    "PlayerAlias",
    "PlayerMatchStat",
    "PlayerSeasonStat",
    "Prediction",
    "ProviderQuota",
    "RawPayload",
    "Season",
    "ServerRole",
    "Team",
    "TeamAlias",
    "TeamLogo",
    "TeamMatchStat",
    "UnmatchedEntity",
    "utcnow",
]
