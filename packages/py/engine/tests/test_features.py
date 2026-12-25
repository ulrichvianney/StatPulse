"""Variables depuis PostgreSQL : contenu des variables, tirs cadrés, instantanés figés."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from engine_db_support import aware, load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_core.models import FeatureSnapshot
from statpulse_engine.features import build_features, save_snapshot
from statpulse_engine.hashing import canonical_hash

AS_OF = datetime(2024, 11, 4, tzinfo=UTC)
WEEK_END = AS_OF + timedelta(days=7)


async def _db(session: AsyncSession, synth: Synthetic) -> tuple[object, list[int]]:
    ref = await load_reference(session, synth)
    await load_fixtures(session, synth, ref, before=AS_OF)
    await load_fixtures(session, synth, ref, after=AS_OF, before=WEEK_END, unplayed=True)
    targets = [
        ref.fixture_ids[int(r["match_id"])]
        for r in synth.rows
        if AS_OF <= aware(r["kickoff"]) < WEEK_END
    ]
    return ref, targets


async def test_history_matches_the_csv(migrated: tuple[AsyncEngine, str], synth: Synthetic) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        _, targets = await _db(session, synth)
        fs = await build_features(session, targets, AS_OF)
    expected = [r for r in synth.rows if aware(r["kickoff"]) < AS_OF]
    assert [m.kickoff for m in fs.history] == [aware(r["kickoff"]) for r in expected]
    first = fs.history[0]
    assert (first.home, first.away) == (expected[0]["home"], expected[0]["away"])
    assert first.season == "2022-23" and first.competition in {"9001", "9002"}
    assert (first.home_goals, first.away_goals) == (
        int(expected[0]["home_goals"]),
        int(expected[0]["away_goals"]),
    )
    # tirs cadrés présents pour SYN1, absents pour SYN2 avant la saison 2024-25
    syn2_old = [m for m in fs.history if m.competition == "9002" and m.season != "2024-25"]
    assert syn2_old and all(m.home_sot is None for m in syn2_old)
    assert all(m.home_sot is not None for m in fs.history if m.competition == "9001")
    # les matchs visés : pas de score, absences connues pour SYN1 (saisons 2023-24 et 2024-25)
    assert {f.match_id for f in fs.fixtures} == set(targets)
    assert all(f.season == "2024-25" for f in fs.fixtures)


async def test_absence_variables_are_weighted_by_previous_season(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        ref, targets = await _db(session, synth)
        fs = await build_features(session, targets, AS_OF)
    fx = next(f for f in fs.fixtures if f.competition == "9001")
    team = fx.home
    gk, defender, attacker, _ = ref.player_ids[team]  # type: ignore[attr-defined]
    a = fx.home_absences
    assert a is not None
    # un défenseur absent + un attaquant incertain (+ le gardien si 2 absents ou plus)
    # parts de minutes en 2023 : GK 2500, DEF 2600, ATT 2700 ; maximum de l'équipe : 2800 (milieu)
    assert a.weighted_def == pytest.approx(2600 / 2800)
    assert a.weighted_att == pytest.approx(0.5 * 2700 / 2800)
    assert a.missing >= 1 and a.questionable == 1
    snap = fs.snapshots[fx.match_id]
    players = {p["player_id"]: p for p in snap["absences"]["home"]["players"]}
    assert players[defender]["position_group"] == "def"
    assert players[defender]["min_share"] == pytest.approx(2600 / 2800)
    assert snap["history"]["matches"] == len(fs.history)


async def test_snapshot_is_idempotent_and_hash_is_reproducible(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        _, targets = await _db(session, synth)
        fs = await build_features(session, targets, AS_OF)
        fid = targets[0]
        first = await save_snapshot(session, fid, AS_OF, fs.snapshots[fid])
        again = await save_snapshot(session, fid, AS_OF, fs.snapshots[fid])
        assert first == again
        assert first.features_hash == canonical_hash(fs.snapshots[fid])
        assert await session.scalar(select(func.count()).select_from(FeatureSnapshot)) == 1
        stored = await session.scalar(
            select(FeatureSnapshot.features).where(FeatureSnapshot.id == first.id)
        )
        assert canonical_hash(stored) == first.features_hash  # JSONB relu = même empreinte
        # un contenu différent est un nouvel instantané (on n'écrase jamais)
        changed = {**fs.snapshots[fid], "version": 99}
        other = await save_snapshot(session, fid, AS_OF, changed)
        assert other.id != first.id
