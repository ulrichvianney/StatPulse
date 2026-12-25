"""Matchs : fixtures, fixture_results, absences, lineups, player_match_stats, player_season_stats.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "fixtures",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("api_sports_id", sa.BigInteger(), nullable=False, unique=True),
        sa.Column("competition_id", sa.Integer(), sa.ForeignKey("competitions.id"), nullable=False),
        sa.Column("season_id", sa.Integer(), sa.ForeignKey("seasons.id"), nullable=False),
        sa.Column("round", sa.String(100), nullable=True),
        sa.Column("kickoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("home_team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("away_team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("is_neutral", sa.Boolean(), nullable=False, server_default="false"),
        _ts("updated_at"),
    )
    op.create_index("ix_fixtures_season_kickoff", "fixtures", ["season_id", "kickoff_at"])
    op.create_index("ix_fixtures_kickoff", "fixtures", ["kickoff_at"])

    op.create_table(
        "fixture_results",
        sa.Column("fixture_id", sa.BigInteger(), sa.ForeignKey("fixtures.id"), primary_key=True),
        sa.Column("ft_home", sa.SmallInteger(), nullable=True),
        sa.Column("ft_away", sa.SmallInteger(), nullable=True),
        sa.Column("et_home", sa.SmallInteger(), nullable=True),
        sa.Column("et_away", sa.SmallInteger(), nullable=True),
        sa.Column("pen_home", sa.SmallInteger(), nullable=True),
        sa.Column("pen_away", sa.SmallInteger(), nullable=True),
        _ts("updated_at"),
    )

    op.create_table(
        "absences",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("fixture_id", sa.BigInteger(), sa.ForeignKey("fixtures.id"), nullable=False),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(200), nullable=True),
        _ts("fetched_at"),
        sa.UniqueConstraint("fixture_id", "player_id", name="uq_absences_fixture_player"),
    )
    op.create_index("ix_absences_fixture_id", "absences", ["fixture_id"])

    op.create_table(
        "lineups",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("fixture_id", sa.BigInteger(), sa.ForeignKey("fixtures.id"), nullable=False),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("is_starter", sa.Boolean(), nullable=False),
        sa.Column("position", sa.String(8), nullable=True),
        sa.Column("shirt_number", sa.SmallInteger(), nullable=True),
        sa.Column("formation", sa.String(16), nullable=True),
        _ts("fetched_at"),
        sa.UniqueConstraint(
            "fixture_id", "team_id", "player_id", name="uq_lineups_fixture_team_player"
        ),
    )
    op.create_index("ix_lineups_fixture_id", "lineups", ["fixture_id"])

    op.create_table(
        "player_match_stats",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("fixture_id", sa.BigInteger(), sa.ForeignKey("fixtures.id"), nullable=False),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("minutes", sa.SmallInteger(), nullable=True),
        sa.Column("rating", sa.Numeric(4, 2), nullable=True),
        sa.Column("goals", sa.SmallInteger(), nullable=True),
        sa.Column("assists", sa.SmallInteger(), nullable=True),
        sa.Column("stats", postgresql.JSONB(), nullable=True),
        _ts("fetched_at"),
        sa.UniqueConstraint(
            "fixture_id", "team_id", "player_id", name="uq_pms_fixture_team_player"
        ),
    )
    op.create_index("ix_player_match_stats_fixture_id", "player_match_stats", ["fixture_id"])

    op.create_table(
        "player_season_stats",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("season_id", sa.Integer(), sa.ForeignKey("seasons.id"), nullable=False),
        sa.Column("appearances", sa.SmallInteger(), nullable=True),
        sa.Column("minutes", sa.Integer(), nullable=True),
        sa.Column("rating", sa.Numeric(4, 2), nullable=True),
        sa.Column("goals", sa.SmallInteger(), nullable=True),
        sa.Column("assists", sa.SmallInteger(), nullable=True),
        sa.Column("position", sa.String(32), nullable=True),
        sa.Column("stats", postgresql.JSONB(), nullable=True),
        _ts("fetched_at"),
        sa.UniqueConstraint("player_id", "team_id", "season_id", name="uq_pss_player_team_season"),
    )
    op.create_index("ix_player_season_stats_season_id", "player_season_stats", ["season_id"])


def downgrade() -> None:
    op.drop_table("player_season_stats")
    op.drop_table("player_match_stats")
    op.drop_table("lineups")
    op.drop_table("absences")
    op.drop_table("fixture_results")
    op.drop_table("fixtures")
