"""Test obligatoire (règle 2) : des données postérieures à `as_of` ne changent rien.

Une base ne contient d'abord que ce qui était connu à `as_of` (plus les matchs à pronostiquer,
non joués). On calcule variables, instantanés et probabilités ; puis on ajoute tout ce qui
existerait « plus tard » (résultats des matchs visés, matchs suivants, tirs cadrés, absences
signalées après coup, statistiques de la saison en cours) et on exige des résultats identiques
au bit près.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from engine_db_support import Loaded, aware, finish_fixtures, load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_core.models import Absence, Fixture, PlayerSeasonStat
from statpulse_engine import CONFIG_C, Predictor
from statpulse_engine.features import FeatureError, FeatureSet, build_features

AS_OF = datetime(2024, 11, 4, tzinfo=UTC)
WEEK_END = AS_OF + timedelta(days=7)


async def _baseline(session: AsyncSession, synth: Synthetic) -> tuple[Loaded, list[int]]:
    ref = await load_reference(session, synth)
    await load_fixtures(session, synth, ref, before=AS_OF)
    await load_fixtures(session, synth, ref, after=AS_OF, before=WEEK_END, unplayed=True)
    targets = [
        ref.fixture_ids[int(r["match_id"])]
        for r in synth.rows
        if AS_OF <= aware(r["kickoff"]) < WEEK_END
    ]
    assert targets
    return ref, targets


def _predict(fs: FeatureSet, absences: bool) -> list[object]:
    engine = Predictor(CONFIG_C, use_absences=absences).fit(fs.history, fs.as_of)
    return list(engine.predict(fs.fixtures))


async def _add_future_data(session: AsyncSession, synth: Synthetic, ref: Loaded) -> None:
    # 1. résultats et tirs cadrés des matchs visés, puis tous les matchs suivants
    await finish_fixtures(session, synth, ref, AS_OF, WEEK_END)
    await load_fixtures(session, synth, ref, after=WEEK_END)
    # 2. absences signalées après as_of : pour les matchs visés, pour le passé et pour le futur
    late = AS_OF + timedelta(hours=6)
    team_keys = {tid: key for key, tid in ref.team_ids.items()}
    recent = select(Fixture).order_by(Fixture.kickoff_at.desc()).limit(60)
    past = select(Fixture).where(Fixture.kickoff_at < AS_OF).limit(60)  # touche l'historique
    fixtures = [
        *(await session.execute(recent)).scalars(),
        *(await session.execute(past)).scalars(),
    ]
    for i, fx in enumerate(fixtures):
        session.add(
            Absence(
                fixture_id=fx.id,
                team_id=fx.home_team_id,
                player_id=ref.player_ids[team_keys[fx.home_team_id]][3],
                type="Missing Fixture",
                first_type="Missing Fixture",
                fetched_at=late + timedelta(minutes=i),
                first_seen_at=late + timedelta(minutes=i),
            )
        )
    # 3. statistiques de la saison en cours (2024) et suivante : jamais lues pour N-1
    for key, pids in list(ref.player_ids.items())[:8]:
        session.add(
            PlayerSeasonStat(
                player_id=pids[2],
                team_id=ref.team_ids[key],
                season_id=ref.season_ids[(key.split(":")[0], 2024)],
                minutes=3000,
                goals=40,
                assists=20,
                position="Attacker",
            )
        )
    await session.flush()


@pytest.mark.parametrize("absences", [False, True])
async def test_future_data_changes_nothing(
    migrated: tuple[AsyncEngine, str], synth: Synthetic, absences: bool
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        ref, targets = await _baseline(session, synth)
        before = await build_features(session, targets, AS_OF)
        probs_before = _predict(before, absences)
        await session.commit()

        await _add_future_data(session, synth, ref)
        await session.commit()
        after = await build_features(session, targets, AS_OF)
        probs_after = _predict(after, absences)

    assert after.history == before.history
    assert after.fixtures == before.fixtures
    assert after.history_digest == before.history_digest
    assert after.snapshots == before.snapshots
    assert probs_after == probs_before  # égalité exacte, pas seulement à une tolérance
    assert len(before.history) > 700 and len(before.fixtures) == len(targets)


async def test_absences_known_only_before_as_of(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        ref, targets = await _baseline(session, synth)
        known = await build_features(session, targets, AS_OF)
        syn1 = [f for f in known.fixtures if f.competition == "9001"]
        assert syn1 and all(f.home_absences is not None for f in syn1)
        assert any(m.home_absences is not None for m in known.history)

        assert all(f.home_absences_availability == "observed" for f in syn1)

        # une ré-ingestion réécrit fetched_at : sans effet, seul first_seen_at compte
        await session.execute(update(Absence).values(fetched_at=AS_OF + timedelta(days=1)))
        refetched = await build_features(session, targets, AS_OF)
        assert refetched.fixtures == known.fixtures and refetched.history == known.history

        # l'information n'arrive qu'après as_of : à as_of, aucune absence n'est connue
        await session.execute(update(Absence).values(first_seen_at=AS_OF + timedelta(days=1)))
        later = await build_features(session, targets, AS_OF)
        assert all(f.home_absences is None and f.away_absences is None for f in later.fixtures)
        assert all(m.home_absences is None and m.away_absences is None for m in later.history)


async def _mark_estimated(session: AsyncSession) -> None:
    """Toutes les absences deviennent « vues après le match » (backfill)."""
    await session.execute(
        update(Absence).values(
            first_seen_at=datetime(2026, 12, 26, tzinfo=UTC),
            availability="estimated",
            available_at_estimated=select(Fixture.kickoff_at - timedelta(hours=2))
            .where(Fixture.id == Absence.fixture_id)
            .scalar_subquery(),
        )
    )


async def test_estimated_absences_are_used_only_in_replay(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        ref, targets = await _baseline(session, synth)
        await _mark_estimated(session)

        # pronostic en temps réel : une absence vue après le match n'existe pas
        live = await build_features(session, targets, AS_OF)
        assert all(m.home_absences is None for m in live.history)
        assert all(f.home_absences is None for f in live.fixtures)

        # rejeu : connue à coup d'envoi - 2 h, et signalée comme estimée
        replay = await build_features(session, targets, AS_OF, replay=True)
        assert any(m.home_absences is not None for m in replay.history)
        assert all(f.home_absences is None for f in replay.fixtures)  # coup d'envoi - 2 h > as_of
        target = next(f for f in replay.fixtures if f.competition == "9001")  # avec absences
        near = target.kickoff - timedelta(hours=1)
        close = await build_features(session, [target.match_id], near, replay=True)
        assert close.fixtures[0].home_absences is not None
        assert close.fixtures[0].home_absences_availability == "estimated"
        snap = close.snapshots[target.match_id]
        assert snap["replay"] is True
        assert snap["absences"]["home"]["availability"] == "estimated"
        live_near = await build_features(session, [target.match_id], near)
        assert live_near.fixtures[0].home_absences is None  # jamais en temps réel
        too_early = await build_features(
            session, [target.match_id], target.kickoff - timedelta(hours=3), replay=True
        )
        assert too_early.fixtures[0].home_absences is None


async def test_result_known_only_after_delay(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    """Un match terminé depuis moins de 3 h n'entre pas dans l'historique."""
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        ref, targets = await _baseline(session, synth)
        row = next(r for r in synth.rows if aware(r["kickoff"]) < AS_OF)
        fid = ref.fixture_ids[int(row["match_id"])]
        fixture = await session.get(Fixture, fid)
        assert fixture is not None
        for hours, expected in ((1, False), (2, False), (4, True)):
            fixture.kickoff_at = AS_OF - timedelta(hours=hours)
            await session.flush()
            fs = await build_features(session, targets, AS_OF)
            assert (fid in {m.match_id for m in fs.history}) is expected


async def test_started_match_cannot_be_predicted(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        ref, targets = await _baseline(session, synth)
        with pytest.raises(FeatureError, match="déjà commencé"):
            await build_features(session, targets, WEEK_END)


async def test_absence_type_changed_after_as_of_changes_nothing(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    """Un « incertain » devenu « absent » après as_of reste « incertain » à as_of."""
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        ref, targets = await _baseline(session, synth)
        before = await build_features(session, targets, AS_OF)
        later = AS_OF + timedelta(days=1)
        await session.execute(
            update(Absence)
            .where(Absence.type == "Questionable")
            .values(type="Missing Fixture", type_since=later)
        )
        after = await build_features(session, targets, AS_OF)
        assert after.fixtures == before.fixtures and after.history == before.history
        assert after.snapshots == before.snapshots
        # une fois le changement connu (as_of postérieur), il compte
        await session.execute(update(Absence).values(type_since=AS_OF - timedelta(days=30)))
        known = await build_features(session, targets, AS_OF)
        assert known.fixtures != before.fixtures


async def test_estimated_absence_type_changed_later_changes_nothing(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    """Ligne backfillée (estimée) d'un match passé, puis ré-ingérée avec un autre type."""
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        ref, targets = await _baseline(session, synth)
        seen = AS_OF - timedelta(days=200)  # backfill bien avant as_of
        await session.execute(
            update(Absence).values(
                first_seen_at=seen,
                type_since=seen,
                availability="estimated",
                available_at_estimated=select(Fixture.kickoff_at - timedelta(hours=2))
                .where(Fixture.id == Absence.fixture_id)
                .scalar_subquery(),
            )
        )
        before = await build_features(session, targets, AS_OF)
        await session.execute(
            update(Absence)
            .where(Absence.type == "Questionable")
            .values(type="Missing Fixture", type_since=AS_OF + timedelta(days=1))
        )
        after = await build_features(session, targets, AS_OF)
        assert after.history == before.history and after.snapshots == before.snapshots
        replay_after = await build_features(session, targets, AS_OF, replay=True)
        assert replay_after.history == before.history
