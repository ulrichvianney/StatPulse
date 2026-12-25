"""Variables du moteur : statistiques d'équipe par match et instantanés figés des variables."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from statpulse_core.models.base import Base, utcnow


class TeamMatchStat(Base):
    """Statistiques d'une équipe sur un match (détail des matchs, plan Pro).

    `shots_on_target` alimente le modèle B ; sans elle, le moteur se replie sur la
    configuration A et le signale dans `data_quality`.
    """

    __tablename__ = "team_match_stats"
    __table_args__ = (UniqueConstraint("fixture_id", "team_id", name="uq_tms_fixture_team"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False, index=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    shots_on_target: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    shots_total: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class FeatureSnapshot(Base):
    """Variables utilisées pour un pronostic, figées (JSONB + empreinte sha256).

    Ajout seul par convention : une variable ne se corrige pas, on ajoute un nouvel instantané.
    """

    __tablename__ = "feature_snapshots"
    __table_args__ = (
        UniqueConstraint("fixture_id", "as_of", "features_hash", name="uq_feature_snapshot"),
        Index("ix_feature_snapshots_fixture_as_of", "fixture_id", "as_of"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    features: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    features_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
