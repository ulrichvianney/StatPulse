"""Cotes : heure de mise à jour chez le fournisseur.

`odds_snapshots.provider_updated_at` : champ `update` de `/odds`. Une cote relevée juste avant le
coup d'envoi peut dater de plusieurs heures chez le fournisseur : le CLV interne doit le savoir.
`captured_at` reste l'heure du relevé (point-in-time).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "odds_snapshots",
        sa.Column("provider_updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("odds_snapshots", "provider_updated_at")
