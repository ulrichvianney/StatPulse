"""Comptes, identités Apple/Google, jetons de rafraîchissement, droits VIP, webhooks RevenueCat.

Tables du schéma `public` (communes aux modes normal et démo) : un compte et ses droits sont
des faits réels, la démo ne rejoue que les pronostics.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, nullable: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _created() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("locale", sa.String(8), nullable=False, server_default="fr"),
        _ts("adult_confirmed_at"),
        _created(),
        sa.CheckConstraint("country ~ '^[A-Z]{2}$'", name="ck_users_country"),
    )
    op.create_index(
        "uq_users_email", "users", ["email"], unique=True, postgresql_where="email IS NOT NULL"
    )
    op.create_table(
        "auth_identities",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        _created(),
        sa.UniqueConstraint("provider", "subject", name="uq_auth_identities_provider_subject"),
        sa.CheckConstraint("provider IN ('apple', 'google')", name="ck_auth_identities_provider"),
    )
    op.create_index("ix_auth_identities_user_id", "auth_identities", ["user_id"])
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("family", postgresql.UUID(as_uuid=True), nullable=False),
        _ts("expires_at"),
        _ts("revoked_at", nullable=True),
        _created(),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("ix_refresh_tokens_family", "refresh_tokens", ["family"])
    op.create_table(
        "entitlements",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("entitlement", sa.String(64), primary_key=True),
        _ts("expires_at", nullable=True),
        sa.Column("product_id", sa.String(200), nullable=True),
        sa.Column("last_event_id", sa.String(100), nullable=False),
        _ts("last_event_at"),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "revenuecat_events",
        sa.Column("event_id", sa.String(100), primary_key=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("app_user_id", sa.String(200), nullable=True),
        _ts("event_at", nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("payload", postgresql.JSONB, nullable=False),
        sa.Column(
            "received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "status IN ('applied', 'ignored', 'stale')", name="ck_revenuecat_events_status"
        ),
    )
    op.create_index("ix_revenuecat_events_app_user_id", "revenuecat_events", ["app_user_id"])


def downgrade() -> None:
    op.drop_table("revenuecat_events")
    op.drop_table("entitlements")
    op.drop_table("refresh_tokens")
    op.drop_table("auth_identities")
    op.drop_index("uq_users_email", table_name="users")
    op.drop_table("users")
