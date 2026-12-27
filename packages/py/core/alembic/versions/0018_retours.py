"""Retours envoyés depuis l'app (Compte → Donner un avis).

Table du schéma `public` (commune aux deux modes) ; supprimée avec le compte. La capture est
facultative et n'existe qu'avec la date de l'accord explicite de l'utilisateur.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "feedback",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("app_version", sa.String(32), nullable=False),
        sa.Column("platform", sa.String(8), nullable=False),
        sa.Column("screenshot", sa.LargeBinary, nullable=True),
        sa.Column("screenshot_consent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("platform IN ('ios', 'android')", name="ck_feedback_platform"),
        sa.CheckConstraint("char_length(message) BETWEEN 1 AND 4000", name="ck_feedback_message"),
        sa.CheckConstraint(
            "(screenshot IS NULL) = (screenshot_consent_at IS NULL)", name="ck_feedback_consent"
        ),
    )
    op.create_index("ix_feedback_user_id", "feedback", ["user_id"])
    op.create_index("ix_feedback_created_at", "feedback", ["created_at"])


def downgrade() -> None:
    op.drop_table("feedback")
