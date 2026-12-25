"""Registre de modèles, pronostics, journal chaîné et hashes quotidiens (ajout seul).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPEND_ONLY = ("predictions", "prediction_ledger", "ledger_daily_hashes", "feature_snapshots")


def _ts(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "model_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("model_version", sa.String(64), nullable=False),
        sa.Column("config", postgresql.JSONB(), nullable=False),
        sa.Column("config_hash", sa.String(64), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("training_period", postgresql.JSONB(), nullable=False),
        sa.Column("backtest_metrics", postgresql.JSONB(), nullable=True),
        _ts("created_at"),
        sa.UniqueConstraint("config_hash", "code_hash", name="uq_model_version_hashes"),
    )
    op.create_table(
        "predictions",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("fixture_id", sa.BigInteger(), sa.ForeignKey("fixtures.id"), nullable=False),
        sa.Column(
            "model_version_id", sa.Integer(), sa.ForeignKey("model_versions.id"), nullable=False
        ),
        sa.Column(
            "feature_snapshot_id",
            sa.BigInteger(),
            sa.ForeignKey("feature_snapshots.id"),
            nullable=False,
        ),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("p_home", sa.Float(), nullable=False),
        sa.Column("p_draw", sa.Float(), nullable=False),
        sa.Column("p_away", sa.Float(), nullable=False),
        sa.Column("output", postgresql.JSONB(), nullable=False),
        sa.Column("output_hash", sa.String(64), nullable=False),
        _ts("created_at"),
        sa.UniqueConstraint("fixture_id", "model_version_id", "as_of", name="uq_prediction_run"),
        sa.CheckConstraint("status IN ('provisional', 'final')", name="ck_predictions_status"),
    )
    op.create_index("ix_predictions_fixture", "predictions", ["fixture_id"])

    op.create_table(
        "prediction_ledger",
        sa.Column("seq", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("entry_type", sa.String(16), nullable=False),
        sa.Column("prediction_id", sa.BigInteger(), sa.ForeignKey("predictions.id")),
        sa.Column("references_seq", sa.BigInteger(), sa.ForeignKey("prediction_ledger.seq")),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("hash", sa.String(64), nullable=False, unique=True),
        sa.CheckConstraint(
            "entry_type IN ('publish', 'cancel', 'supersede')", name="ck_ledger_entry_type"
        ),
        sa.CheckConstraint(
            "(entry_type = 'publish' AND prediction_id IS NOT NULL AND references_seq IS NULL)"
            " OR (entry_type = 'cancel' AND prediction_id IS NULL AND references_seq IS NOT NULL"
            " AND reason IS NOT NULL)"
            " OR (entry_type = 'supersede' AND prediction_id IS NOT NULL"
            " AND references_seq IS NOT NULL AND reason IS NOT NULL)",
            name="ck_ledger_shape",
        ),
        sa.CheckConstraint("references_seq IS NULL OR references_seq < seq", name="ck_ledger_ref"),
    )
    op.create_index("ix_ledger_prediction", "prediction_ledger", ["prediction_id"])
    op.create_index(
        "uq_ledger_reference",
        "prediction_ledger",
        ["references_seq"],
        unique=True,
        postgresql_where=sa.text("references_seq IS NOT NULL"),
    )
    op.create_table(
        "ledger_daily_hashes",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column(
            "last_seq", sa.BigInteger(), sa.ForeignKey("prediction_ledger.seq"), nullable=False
        ),
        sa.Column("last_hash", sa.String(64), nullable=False),
        _ts("created_at"),
    )

    op.execute(
        """
        CREATE FUNCTION refuse_modification() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION '% est en ajout seul (% interdit) : ajouter une ligne de correction',
                TG_TABLE_NAME, TG_OP;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    for table in APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_no_update_delete BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION refuse_modification()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION refuse_modification()"
        )


def downgrade() -> None:
    for table in reversed(APPEND_ONLY):
        op.execute(f"DROP TRIGGER {table}_no_truncate ON {table}")
        op.execute(f"DROP TRIGGER {table}_no_update_delete ON {table}")
    op.execute("DROP FUNCTION refuse_modification()")
    op.drop_table("ledger_daily_hashes")
    op.drop_index("uq_ledger_reference", table_name="prediction_ledger")
    op.drop_index("ix_ledger_prediction", table_name="prediction_ledger")
    op.drop_table("prediction_ledger")
    op.drop_index("ix_predictions_fixture", table_name="predictions")
    op.drop_table("predictions")
    op.drop_table("model_versions")
