"""Variables du moteur : team_match_stats (tirs cadrés) et feature_snapshots.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "team_match_stats",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("fixture_id", sa.BigInteger(), sa.ForeignKey("fixtures.id"), nullable=False),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("shots_on_target", sa.SmallInteger(), nullable=True),
        sa.Column("shots_total", sa.SmallInteger(), nullable=True),
        _ts("fetched_at"),
        sa.UniqueConstraint("fixture_id", "team_id", name="uq_tms_fixture_team"),
    )
    op.create_index("ix_team_match_stats_fixture_id", "team_match_stats", ["fixture_id"])

    op.create_table(
        "feature_snapshots",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("fixture_id", sa.BigInteger(), sa.ForeignKey("fixtures.id"), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("features", postgresql.JSONB(), nullable=False),
        sa.Column("features_hash", sa.String(64), nullable=False),
        _ts("created_at"),
        sa.UniqueConstraint("fixture_id", "as_of", "features_hash", name="uq_feature_snapshot"),
    )
    op.create_index(
        "ix_feature_snapshots_fixture_as_of", "feature_snapshots", ["fixture_id", "as_of"]
    )


def downgrade() -> None:
    op.drop_table("feature_snapshots")
    op.drop_table("team_match_stats")
