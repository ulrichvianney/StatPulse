"""Appareils, préférences de notification, matchs suivis, jeu responsable, notifications.

Tables du schéma `public` (communes aux deux modes) ; supprimées avec le compte.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _user(primary_key: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "user_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=primary_key,
        nullable=False,
    )


def _ts(name: str, nullable: bool = False, default: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.func.now() if default else None,
    )


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        _user(),
        sa.Column("expo_token", sa.String(255), nullable=False, unique=True),
        sa.Column("platform", sa.String(8), nullable=False),
        sa.Column("locale", sa.String(8), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        _ts("created_at", default=True),
        _ts("updated_at", default=True),
        sa.CheckConstraint("platform IN ('ios', 'android')", name="ck_devices_platform"),
        sa.CheckConstraint("locale IN ('fr', 'en')", name="ck_devices_locale"),
    )
    op.create_index("ix_devices_user_id", "devices", ["user_id"])
    op.create_table(
        "notification_preferences",
        _user(primary_key=True),
        sa.Column("followed_updates", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("new_predictions", sa.Boolean, nullable=False, server_default="false"),
        _ts("updated_at", default=True),
    )
    op.create_table(
        "followed_fixtures",
        _user(primary_key=True),
        sa.Column("fixture_id", sa.BigInteger, sa.ForeignKey("fixtures.id"), primary_key=True),
        _ts("created_at", default=True),
    )
    op.create_index("ix_followed_fixtures_fixture_id", "followed_fixtures", ["fixture_id"])
    op.create_table(
        "responsible_gaming",
        _user(primary_key=True),
        sa.Column("daily_notification_cap", sa.SmallInteger, nullable=False, server_default="3"),
        _ts("paused_until", nullable=True),
        _ts("updated_at", default=True),
        sa.CheckConstraint("daily_notification_cap BETWEEN 0 AND 10", name="ck_rg_daily_cap"),
    )
    op.create_table(
        "notifications",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        _user(),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("dedupe_key", sa.String(100), nullable=False),
        sa.Column("fixture_id", sa.BigInteger, nullable=True),
        sa.Column("params", postgresql.JSONB, nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        _ts("created_at"),
        _ts("expires_at"),
        _ts("sent_at", nullable=True),
        _ts("sent_real_at", nullable=True),
        sa.Column("error", sa.String(200), nullable=True),
        sa.UniqueConstraint("user_id", "mode", "dedupe_key", name="uq_notifications_dedupe"),
        sa.CheckConstraint("mode IN ('normal', 'demo')", name="ck_notifications_mode"),
        sa.CheckConstraint(
            "kind IN ('followed_update', 'new_predictions')", name="ck_notifications_kind"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'skipped_pause', 'skipped_cap', 'skipped_no_device',"
            " 'expired', 'failed')",
            name="ck_notifications_status",
        ),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_pending", "notifications", ["mode", "status", "expires_at"])
    op.create_index("ix_notifications_user_sent", "notifications", ["user_id", "sent_real_at"])


def downgrade() -> None:
    for table in (
        "notifications",
        "responsible_gaming",
        "followed_fixtures",
        "notification_preferences",
        "devices",
    ):
        op.drop_table(table)
