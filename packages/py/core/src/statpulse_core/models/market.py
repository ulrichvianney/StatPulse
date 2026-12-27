"""Marché : cotes collectées pour mesurer le CLV en interne. Jamais affichées (décision 1).

`captured_at` : heure du relevé (point-in-time). `provider_updated_at` : dernière mise à jour
des cotes chez le fournisseur ; une cote relevée avant le coup d'envoi peut dater de plusieurs
heures.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from statpulse_core.models.base import Base


class OddsSnapshot(Base):
    __tablename__ = "odds_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "fixture_id", "bookmaker", "market", "outcome", "captured_at", name="uq_odds_snapshot"
        ),
        Index("ix_odds_snapshots_fixture_captured", "fixture_id", "captured_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False)
    bookmaker: Mapped[str] = mapped_column(String(64), nullable=False)
    market: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(64), nullable=False)
    odd: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    provider_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
