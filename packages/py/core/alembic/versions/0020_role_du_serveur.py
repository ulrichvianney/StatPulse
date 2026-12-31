"""Rôle de la base sur le serveur (`server_role`) : production ou démo (docs/adr/0020).

Une seule ligne, écrite au premier déploiement par `statpulse server claim` et jamais modifiée
ni supprimée (triggers) : une pile de démonstration refuse ainsi la base de production, et la
production refuse la base de démonstration. La bascule de la démo vers la production supprime
la base de démonstration entière ; elle ne change jamais le rôle d'une base.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "server_role",
        sa.Column("id", sa.SmallInteger, primary_key=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column(
            "claimed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("id = 1", name="ck_server_role_single_row"),
        sa.CheckConstraint("role IN ('production', 'demo')", name="ck_server_role_role"),
    )
    op.execute(
        """
        CREATE FUNCTION server_role_refuse_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'server_role ne change jamais (% interdit) : une base garde son rôle',
                TG_OP;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER server_role_no_update_delete BEFORE UPDATE OR DELETE ON server_role
        FOR EACH ROW EXECUTE FUNCTION server_role_refuse_change()
        """
    )
    op.execute(
        """
        CREATE TRIGGER server_role_no_truncate BEFORE TRUNCATE ON server_role
        FOR EACH STATEMENT EXECUTE FUNCTION server_role_refuse_change()
        """
    )


def downgrade() -> None:
    op.drop_table("server_role")
    op.execute("DROP FUNCTION server_role_refuse_change()")
