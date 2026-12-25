"""Marché : odds_snapshots (cotes collectées en interne, jamais affichées).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "odds_snapshots",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("fixture_id", sa.BigInteger(), sa.ForeignKey("fixtures.id"), nullable=False),
        sa.Column("bookmaker", sa.String(64), nullable=False),
        sa.Column("market", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(64), nullable=False),
        sa.Column("odd", sa.Numeric(8, 3), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "fixture_id", "bookmaker", "market", "outcome", "captured_at", name="uq_odds_snapshot"
        ),
    )
    op.create_index(
        "ix_odds_snapshots_fixture_captured", "odds_snapshots", ["fixture_id", "captured_at"]
    )


def downgrade() -> None:
    op.drop_table("odds_snapshots")
