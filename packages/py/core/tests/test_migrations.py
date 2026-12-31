"""Les migrations créent tout le schéma, se défont une à une et collent aux modèles."""

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from statpulse_core.models import Base
from statpulse_core.testing import run_alembic

EXPECTED_TABLES = {
    "feature_flags", "job_runs", "raw_payloads", "provider_quota", "unmatched_entities",
    "competitions", "seasons", "teams", "team_aliases", "players", "player_aliases",
    "fixtures", "fixture_results", "absences", "lineups", "player_match_stats",
    "player_season_stats", "odds_snapshots", "team_match_stats", "feature_snapshots",
    "model_versions", "predictions", "prediction_ledger", "ledger_daily_hashes",
    "prediction_settlements", "demo_clock",
    "users", "auth_identities", "refresh_tokens", "entitlements", "revenuecat_events",
    "ledger_publications",
    "devices", "notification_preferences", "followed_fixtures", "responsible_gaming",
    "notifications",
    "admin_users", "admin_sessions", "audit_log", "account_deletions",
    "email_tokens", "fixture_details", "feedback", "team_logos", "server_role",
}  # fmt: skip
REVISIONS = ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011",
             "0012", "0013", "0014", "0015", "0016", "0017", "0018", "0019",
             "0020", "0021"]  # fmt: skip


def _tables(sync_conn: Connection) -> set[str]:
    return set(inspect(sync_conn).get_table_names()) - {"alembic_version"}


async def test_upgrade_head_creates_whole_schema(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    async with engine.connect() as conn:
        assert await conn.run_sync(_tables) == EXPECTED_TABLES
        flag = await conn.scalar(
            text("SELECT enabled FROM feature_flags WHERE key = 'value_bets_enabled'")
        )
    assert flag is False


async def test_downgrade_one_revision_at_a_time(migrated: tuple[AsyncEngine, str]) -> None:
    engine, schema = migrated
    for target in [*REVISIONS[:-1][::-1], "base"]:
        await run_alembic(engine, schema, "downgrade", target)
    async with engine.connect() as conn:
        assert await conn.run_sync(_tables) == set()
    await run_alembic(engine, schema, "upgrade", "head")
    async with engine.connect() as conn:
        assert await conn.run_sync(_tables) == EXPECTED_TABLES


async def test_models_match_migrations(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    async with engine.connect() as conn:

        def diff(sync_conn: Connection) -> list[object]:
            ctx = MigrationContext.configure(sync_conn)
            return list(compare_metadata(ctx, Base.metadata))

        assert await conn.run_sync(diff) == []


async def test_raw_payloads_refuse_update(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO raw_payloads (provider, endpoint, params, params_hash, body, status)"
                " VALUES ('api_sports', 'status', '{}', 'h1', '{}', 200)"
            )
        )
    with pytest.raises(DBAPIError, match="ajout seul"):
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE raw_payloads SET status = 500"))
