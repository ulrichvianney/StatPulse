"""Publication externe des hashes quotidiens (dépôt public `statpulse-ledger`).

Table du schéma `public` uniquement : la chaîne démo n'est jamais publiée. En ajout seul, comme
le journal (fonction `refuse_modification` de la migration 0007).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ledger_publications",
        sa.Column("day", sa.Date, sa.ForeignKey("ledger_daily_hashes.day"), primary_key=True),
        sa.Column("last_hash", sa.String(64), nullable=False),
        sa.Column("path", sa.String(200), nullable=False),
        sa.Column("url", sa.String(500), nullable=False),
        sa.Column("commit_sha", sa.String(64), nullable=True),
        sa.Column(
            "published_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute(
        "CREATE TRIGGER ledger_publications_no_update_delete BEFORE UPDATE OR DELETE ON "
        "ledger_publications FOR EACH ROW EXECUTE FUNCTION refuse_modification()"
    )
    op.execute(
        "CREATE TRIGGER ledger_publications_no_truncate BEFORE TRUNCATE ON ledger_publications "
        "FOR EACH STATEMENT EXECUTE FUNCTION refuse_modification()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS ledger_publications_no_truncate ON ledger_publications")
    op.execute("DROP TRIGGER IF EXISTS ledger_publications_no_update_delete ON ledger_publications")
    op.drop_table("ledger_publications")
