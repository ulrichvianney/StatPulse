"""Révocation Sign in with Apple : jeton de rafraîchissement d'Apple dans `auth_identities`.

Apple exige qu'une app qui propose Sign in with Apple révoque l'autorisation quand le compte est
supprimé. Le code d'autorisation reçu à la connexion est échangé contre un jeton de
rafraîchissement, gardé avec l'identifiant de l'app qui l'a obtenu, et révoqué à la suppression.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("auth_identities", sa.Column("apple_refresh_token", sa.String(1024)))
    op.add_column("auth_identities", sa.Column("apple_client_id", sa.String(255)))


def downgrade() -> None:
    op.drop_column("auth_identities", "apple_client_id")
    op.drop_column("auth_identities", "apple_refresh_token")
