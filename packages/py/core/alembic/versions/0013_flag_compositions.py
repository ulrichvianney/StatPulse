"""Flag `official_lineups_available` (false) : compositions officielles récupérables.

Le plan gratuit d'API-Sports ne les fournit pas à temps. L'app n'annonce « avec les
compositions officielles » que si ce flag est vrai, et seulement en mode normal.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KEY = "official_lineups_available"


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO feature_flags (key, country, platform, enabled, updated_at) "
            "VALUES (:key, '*', '*', false, now()) ON CONFLICT DO NOTHING"
        ).bindparams(key=KEY)
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM feature_flags WHERE key = :key").bindparams(key=KEY))
