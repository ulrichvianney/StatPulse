"""Liens envoyés par e-mail : suppression du compte depuis le site, nouveau mot de passe.

- `email_tokens` : jetons à usage unique (hash seulement), effacés avec le compte ;
- `auth_identities.email_hash` : empreinte HMAC de l'adresse vérifiée Apple/Google ;
- `account_deletions.source` accepte `web` (suppression confirmée par e-mail).

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "email_tokens",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("purpose", sa.String(8), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("purpose IN ('delete', 'reset')", name="ck_email_tokens_purpose"),
    )
    op.create_index("ix_email_tokens_user_id", "email_tokens", ["user_id"])
    op.add_column("auth_identities", sa.Column("email_hash", sa.String(64), nullable=True))
    op.create_index("ix_auth_identities_email_hash", "auth_identities", ["email_hash"])
    op.drop_constraint("ck_account_deletion_source", "account_deletions", type_="check")
    op.create_check_constraint(
        "ck_account_deletion_source", "account_deletions", "source IN ('self', 'web', 'admin')"
    )


def downgrade() -> None:
    # `account_deletions` est en ajout seul : d'éventuelles traces `web` ne peuvent pas être
    # effacées, la contrainte qui les accepte reste donc en place
    op.drop_index("ix_auth_identities_email_hash", table_name="auth_identities")
    op.drop_column("auth_identities", "email_hash")
    op.drop_index("ix_email_tokens_user_id", table_name="email_tokens")
    op.drop_table("email_tokens")
