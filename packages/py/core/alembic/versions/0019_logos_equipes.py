"""Logos des équipes (`team_logos`) et drapeau `team_logos_enabled` (false).

Table du schéma `public`, comme les équipes (commune aux modes normal et démo). L'API sert les
logos elle-même ; tant que le drapeau est désactivé partout, ni l'app ni la passe de nuit ne les
utilisent.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KEY = "team_logos_enabled"


def upgrade() -> None:
    op.create_table(
        "team_logos",
        sa.Column(
            "team_id",
            sa.Integer,
            sa.ForeignKey("teams.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("external_id", sa.String(64), nullable=False),
        sa.Column("content_type", sa.String(32), nullable=False),
        sa.Column("data", sa.LargeBinary, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute(
        sa.text(
            "INSERT INTO feature_flags (key, country, platform, enabled, updated_at) "
            "VALUES (:key, '*', '*', false, now()) ON CONFLICT DO NOTHING"
        ).bindparams(key=KEY)
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM feature_flags WHERE key = :key").bindparams(key=KEY))
    op.drop_table("team_logos")
