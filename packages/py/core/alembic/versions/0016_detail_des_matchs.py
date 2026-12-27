"""Plan Pro : couverture des saisons et détail des matchs lu chez le fournisseur.

- `seasons.coverage` : ce que le fournisseur couvre pour la saison (`/leagues`) ;
- `fixture_details` : un match dont le détail (`/fixtures?ids=`) a été lu, avec ce qu'il
  contenait (statistiques, compositions, statistiques joueurs), son statut à la lecture et le
  nombre de réponses d'affilée d'où il manquait.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.add_column("seasons", sa.Column("coverage", postgresql.JSONB(), nullable=True))
    op.create_table(
        "fixture_details",
        sa.Column("fixture_id", sa.BigInteger(), sa.ForeignKey("fixtures.id"), primary_key=True),
        sa.Column("fixture_status", sa.String(8), nullable=False),
        sa.Column("has_statistics", sa.Boolean(), nullable=False),
        sa.Column("has_lineups", sa.Boolean(), nullable=False),
        sa.Column("has_players", sa.Boolean(), nullable=False),
        sa.Column("missing_reads", sa.SmallInteger(), nullable=False, server_default="0"),
        _ts("first_fetched_at"),
        _ts("fetched_at"),
    )


def downgrade() -> None:
    op.drop_table("fixture_details")
    op.drop_column("seasons", "coverage")
