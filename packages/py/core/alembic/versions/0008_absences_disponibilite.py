"""Absences : date de première observation et disponibilité (point-in-time).

`fetched_at` est réécrit à chaque ingestion ; `first_seen_at` ne l'est jamais et sert au
point-in-time. Une absence vue pour la première fois après le coup d'envoi (backfill) est
`estimated` : on suppose qu'elle était connue 2 h avant le match (`available_at_estimated`),
hypothèse réservée aux rejeux et aux backtests, jamais aux pronostics publiés en temps réel.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "absences",
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.add_column(
        "absences",
        sa.Column("availability", sa.String(16), nullable=False, server_default="observed"),
    )
    op.add_column(
        "absences", sa.Column("available_at_estimated", sa.DateTime(timezone=True), nullable=True)
    )
    # type à la première observation et date du type courant : le moteur lit le type valable à
    # as_of (le type courant si `type_since <= as_of`, sinon le premier type observé)
    op.add_column("absences", sa.Column("first_type", sa.String(32), nullable=True))
    op.add_column("absences", sa.Column("type_since", sa.DateTime(timezone=True), nullable=True))
    # lignes existantes : la meilleure date connue est le dernier fetched_at
    op.execute(
        """
        UPDATE absences a SET
            first_seen_at = a.fetched_at,
            first_type = a.type,
            type_since = a.fetched_at,
            availability = CASE WHEN a.fetched_at >= f.kickoff_at THEN 'estimated'
                                ELSE 'observed' END,
            available_at_estimated = CASE WHEN a.fetched_at >= f.kickoff_at
                                          THEN f.kickoff_at - interval '2 hours' END
        FROM fixtures f WHERE f.id = a.fixture_id
        """
    )
    op.alter_column("absences", "first_type", nullable=False)
    op.alter_column("absences", "type_since", nullable=False)
    op.create_check_constraint(
        "ck_absences_availability",
        "absences",
        "(availability = 'observed' AND available_at_estimated IS NULL)"
        " OR (availability = 'estimated' AND available_at_estimated IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_absences_availability", "absences", type_="check")
    op.drop_column("absences", "type_since")
    op.drop_column("absences", "first_type")
    op.drop_column("absences", "available_at_estimated")
    op.drop_column("absences", "availability")
    op.drop_column("absences", "first_seen_at")
