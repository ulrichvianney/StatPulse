"""Mode démonstration (chaîne séparée) et règlement des pronostics.

- `prediction_settlements` : règlement d'un pronostic publié (résultat à 90 min, log loss,
  Brier, favori gagnant), en ajout seul ; base du track record.
- `mode` (`normal` / `demo`) sur `predictions`, `prediction_ledger` et `prediction_settlements`.
- `demo_clock` : état de l'horloge simulée (une ligne).
- Schéma `demo` (ou `<schéma>_demo` hors `public`, pour les tests) : copie des tables du
  journal, avec leurs contraintes et leurs triggers d'ajout seul. Les sessions en mode démo y
  écrivent via `search_path = demo, public`.
- `ledger_mode_guard` : trigger qui refuse toute écriture d'une session d'un mode dans les
  tables de l'autre (`statpulse.mode`, positionné par `statpulse_core.db`).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Tables propres à une chaîne (copiées dans le schéma démo), dans l'ordre des dépendances
CHAIN_TABLES = (
    "model_versions",
    "feature_snapshots",
    "predictions",
    "prediction_ledger",
    "ledger_daily_hashes",
    "prediction_settlements",
)
APPEND_ONLY = CHAIN_TABLES[1:]
MODE_TABLES = ("predictions", "prediction_ledger", "prediction_settlements")


def _schemas() -> tuple[str, str]:
    base = op.get_bind().execute(sa.text("SELECT current_schema()")).scalar_one()
    return base, ("demo" if base == "public" else f"{base}_demo")


def upgrade() -> None:
    base, demo = _schemas()
    op.create_table(
        "prediction_settlements",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "prediction_id", sa.BigInteger(), sa.ForeignKey("predictions.id"), nullable=False
        ),
        sa.Column(
            "ledger_seq", sa.BigInteger(), sa.ForeignKey("prediction_ledger.seq"), nullable=False
        ),
        sa.Column("fixture_id", sa.BigInteger(), sa.ForeignKey("fixtures.id"), nullable=False),
        sa.Column("competition_id", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(1), nullable=False),
        sa.Column("p_home", sa.Float(), nullable=False),
        sa.Column("p_draw", sa.Float(), nullable=False),
        sa.Column("p_away", sa.Float(), nullable=False),
        sa.Column("log_loss", sa.Float(), nullable=False),
        sa.Column("brier", sa.Float(), nullable=False),
        sa.Column("favourite_won", sa.Boolean(), nullable=False),
        sa.Column("replay", sa.Boolean(), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("ledger_seq", name="uq_settlement_ledger_seq"),
        sa.CheckConstraint("outcome IN ('H', 'D', 'A')", name="ck_settlement_outcome"),
    )
    op.create_index("ix_settlements_fixture", "prediction_settlements", ["fixture_id"])
    for table in MODE_TABLES:
        op.add_column(
            table, sa.Column("mode", sa.String(8), nullable=False, server_default="normal")
        )
        op.create_check_constraint(f"ck_{table}_mode", table, "mode = 'normal'")
    op.create_table(
        "demo_clock",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("sim_anchor", sa.DateTime(timezone=True), nullable=False),
        sa.Column("real_anchor", sa.DateTime(timezone=True), nullable=False),
        sa.Column("speed", sa.Float(), nullable=False, server_default="0"),
        sa.Column("processed_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("id = 1", name="ck_demo_clock_single_row"),
    )
    op.execute("""
        CREATE FUNCTION ledger_mode_guard() RETURNS trigger AS $$
        DECLARE
            session_mode text := coalesce(nullif(current_setting('statpulse.mode', true), ''),
                                          'normal');
        BEGIN
            IF session_mode <> TG_ARGV[0] THEN
                RAISE EXCEPTION 'écriture refusée dans %.% (chaîne %) depuis une session %',
                    TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_ARGV[0], session_mode;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
    """)
    for table in CHAIN_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_mode_guard BEFORE INSERT ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION ledger_mode_guard('normal')"
        )
    for table in ("prediction_settlements",):
        op.execute(
            f"CREATE TRIGGER {table}_no_update_delete BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION refuse_modification()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION refuse_modification()"
        )

    # --- schéma démo : mêmes tables, mêmes contraintes, chaîne indépendante ---
    op.execute(f'CREATE SCHEMA "{demo}"')
    for table in CHAIN_TABLES:
        op.execute(f'CREATE TABLE "{demo}".{table} (LIKE "{base}".{table} INCLUDING ALL)')
    # LIKE renomme les contraintes uniques et clés primaires : on reprend les noms d'origine
    # (le code les cite, par exemple dans ON CONFLICT ON CONSTRAINT)
    bind = op.get_bind()
    for table in CHAIN_TABLES:
        pairs = bind.execute(
            sa.text(
                "SELECT d.conname, b.conname FROM pg_constraint b"
                " JOIN pg_constraint d ON d.contype = b.contype AND d.conkey = b.conkey"
                " AND d.conrelid = CAST(:demo_table AS regclass)"
                " WHERE b.conrelid = CAST(:base_table AS regclass)"
                " AND b.contype IN ('p', 'u') AND d.conname <> b.conname"
            ),
            {"demo_table": f'"{demo}".{table}', "base_table": f'"{base}".{table}'},
        ).all()
        for copied, original in pairs:
            op.execute(f'ALTER TABLE "{demo}".{table} RENAME CONSTRAINT "{copied}" TO "{original}"')
    # séquences propres au schéma démo (LIKE copierait celles de la production)
    for table in ("model_versions", "feature_snapshots", "predictions", "prediction_settlements"):
        seq = f'"{demo}".{table}_id_seq'
        op.execute(f'CREATE SEQUENCE {seq} OWNED BY "{demo}".{table}.id')
        op.execute(f"ALTER TABLE \"{demo}\".{table} ALTER COLUMN id SET DEFAULT nextval('{seq}')")
    for table in MODE_TABLES:
        op.execute(f'ALTER TABLE "{demo}".{table} DROP CONSTRAINT ck_{table}_mode')
        op.execute(f"ALTER TABLE \"{demo}\".{table} ALTER COLUMN mode SET DEFAULT 'demo'")
        op.execute(
            f"ALTER TABLE \"{demo}\".{table} ADD CONSTRAINT ck_{table}_mode CHECK (mode = 'demo')"
        )
    foreign_keys = (
        ("feature_snapshots", "fixture_id", f'"{base}".fixtures(id)'),
        ("predictions", "fixture_id", f'"{base}".fixtures(id)'),
        ("predictions", "model_version_id", f'"{demo}".model_versions(id)'),
        ("predictions", "feature_snapshot_id", f'"{demo}".feature_snapshots(id)'),
        ("prediction_ledger", "prediction_id", f'"{demo}".predictions(id)'),
        ("prediction_ledger", "references_seq", f'"{demo}".prediction_ledger(seq)'),
        ("ledger_daily_hashes", "last_seq", f'"{demo}".prediction_ledger(seq)'),
        ("prediction_settlements", "prediction_id", f'"{demo}".predictions(id)'),
        ("prediction_settlements", "ledger_seq", f'"{demo}".prediction_ledger(seq)'),
        ("prediction_settlements", "fixture_id", f'"{base}".fixtures(id)'),
    )
    for table, column, target in foreign_keys:
        op.execute(
            f'ALTER TABLE "{demo}".{table} ADD CONSTRAINT fk_{table}_{column} '
            f"FOREIGN KEY ({column}) REFERENCES {target}"
        )
    for table in CHAIN_TABLES:
        op.execute(
            f'CREATE TRIGGER {table}_mode_guard BEFORE INSERT ON "{demo}".{table} '
            f"FOR EACH ROW EXECUTE FUNCTION \"{base}\".ledger_mode_guard('demo')"
        )
    for table in APPEND_ONLY:
        op.execute(
            f'CREATE TRIGGER {table}_no_update_delete BEFORE UPDATE OR DELETE ON "{demo}".{table}'
            f' FOR EACH ROW EXECUTE FUNCTION "{base}".refuse_modification()'
        )
        op.execute(
            f'CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON "{demo}".{table} '
            f'FOR EACH STATEMENT EXECUTE FUNCTION "{base}".refuse_modification()'
        )


def downgrade() -> None:
    _, demo = _schemas()
    op.execute(f'DROP SCHEMA "{demo}" CASCADE')
    for table in CHAIN_TABLES:
        op.execute(f"DROP TRIGGER {table}_mode_guard ON {table}")
    op.execute("DROP FUNCTION ledger_mode_guard()")
    op.drop_table("demo_clock")
    op.execute("DROP TRIGGER prediction_settlements_no_truncate ON prediction_settlements")
    op.execute("DROP TRIGGER prediction_settlements_no_update_delete ON prediction_settlements")
    op.drop_index("ix_settlements_fixture", table_name="prediction_settlements")
    op.drop_table("prediction_settlements")
    for table in ("predictions", "prediction_ledger"):
        op.drop_constraint(f"ck_{table}_mode", table, type_="check")
        op.drop_column(table, "mode")
