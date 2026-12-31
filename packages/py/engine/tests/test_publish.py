"""Publication d'un pronostic : modèle, variables figées, pronostic, journal, J-1."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from engine_db_support import Loaded, aware, load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core import reference
from statpulse_core.models import (
    FeatureSnapshot,
    Fixture,
    LedgerEntry,
    ModelVersion,
    Prediction,
)
from statpulse_engine import codehash, ledger, service
from statpulse_engine.cli_support import parse_as_of, render_text
from statpulse_engine.codehash import engine_code_hash, library_versions
from statpulse_engine.features import FeatureError
from statpulse_engine.hashing import canonical_hash

AS_OF = datetime(2024, 11, 4, tzinfo=UTC)
WEEK_END = AS_OF + timedelta(days=7)


async def _db(session: AsyncSession, synth: Synthetic, limit: int = 2) -> tuple[Loaded, list[int]]:
    """Historique avant AS_OF + `limit` matchs de la semaine suivante, non joués."""
    ref = await load_reference(session, synth)
    await load_fixtures(session, synth, ref, before=AS_OF)
    week = [
        int(r["match_id"])
        for r in synth.rows
        if AS_OF <= aware(r["kickoff"]) < WEEK_END and r["competition"] == "SYN1"
    ][:limit]
    await load_fixtures(session, synth, ref, match_ids=set(week), unplayed=True)
    return ref, [ref.fixture_ids[m] for m in week]


async def test_publish_writes_model_snapshot_prediction_and_ledger(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth)
        computed = await service.compute(session, targets[0], AS_OF)
        published = await service.publish(session, computed, now=AS_OF)
        assert not published.already_published and published.ledger_seq == 1

        mv = (await session.execute(select(ModelVersion))).scalar_one()
        assert mv.model_version == "C-1" and mv.code_hash == engine_code_hash()
        assert mv.config_hash == computed.config.config_hash()
        assert mv.training_period["libraries"] == library_versions()
        assert mv.backtest_metrics is not None and mv.backtest_metrics == reference.model_metrics()

        prediction = (await session.execute(select(Prediction))).scalar_one()
        assert prediction.output_hash == canonical_hash(prediction.output) == computed.output_hash
        assert prediction.status == "provisional"
        assert prediction.p_home + prediction.p_draw + prediction.p_away == pytest.approx(1.0)
        snapshot = await session.get(FeatureSnapshot, prediction.feature_snapshot_id)
        assert snapshot is not None
        assert canonical_hash(snapshot.features) == snapshot.features_hash
        assert prediction.output["features_hash"] == snapshot.features_hash

        entry = (await session.execute(select(LedgerEntry))).scalar_one()
        assert entry.entry_type == "publish" and entry.prediction_id == prediction.id
        assert entry.payload["output_hash"] == computed.output_hash
        assert entry.payload["code_hash"] == mv.code_hash
        assert entry.payload["probabilities"]["home"] == prediction.p_home
        assert (await ledger.verify(session)).ok

        # le contenu publié répond à l'étape : probabilités, score probable, explications, qualité
        out = prediction.output
        assert out["prediction"]["most_likely_score"] and out["prediction"]["data_quality"]
        assert out["explanation"]["factors"] and out["fixture"]["home"]["name"]


async def test_publishing_twice_is_a_noop_and_changes_conflict(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth, limit=1)
        computed = await service.compute(session, targets[0], AS_OF)
        first = await service.publish(session, computed, now=AS_OF)
        again = await service.publish(session, computed, now=AS_OF + timedelta(minutes=5))
        assert again.already_published and again.ledger_seq == first.ledger_seq
        assert await session.scalar(select(func.count()).select_from(LedgerEntry)) == 1

        altered = service.Computed(
            computed.fixture_id, computed.as_of, computed.config, computed.prediction,
            computed.explanation, computed.snapshot, {**computed.output, "x": 1}, "0" * 64,
        )  # fmt: skip
        with pytest.raises(service.PublishConflict):
            await service.publish(session, altered, now=AS_OF)


async def test_supersede_keeps_both_rows_and_requires_a_reason(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth, limit=1)
        old = await service.compute(session, targets[0], AS_OF - timedelta(days=1))
        first = await service.publish(session, old, now=AS_OF)
        new = await service.compute(session, targets[0], AS_OF)
        with pytest.raises(ledger.LedgerError, match="motif"):
            await service.publish(session, new, supersede_seq=first.ledger_seq, reason=" ")
    async with AsyncSession(engine) as session, session.begin():
        new = await service.compute(session, targets[0], AS_OF)
        second = await service.publish(
            session, new, status="final", supersede_seq=1, reason="données d'absences complétées",
            now=AS_OF + timedelta(hours=1),
        )  # fmt: skip
        rows = (
            (await session.execute(select(LedgerEntry).order_by(LedgerEntry.seq))).scalars().all()
        )
        assert [r.entry_type for r in rows] == ["publish", "supersede"]
        assert rows[1].references_seq == 1 and rows[1].reason and second.ledger_seq == 2
        assert await session.scalar(select(func.count()).select_from(Prediction)) == 2
        assert (await ledger.verify(session)).ok


async def test_started_match_is_refused(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth, limit=1)
        with pytest.raises(FeatureError, match="déjà commencé"):
            await service.compute(session, targets[0], WEEK_END)


async def test_predict_day_publishes_once_and_skips_started_matches(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session, session.begin():
        _, targets = await _db(session, synth, limit=2)
        started = await session.get(Fixture, targets[1])
        assert started is not None
        day = (await session.get(Fixture, targets[0])).kickoff_at.date()  # type: ignore[union-attr]
        started.kickoff_at = datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(
            hours=1
        )
    now = datetime.combine(day, datetime.min.time(), tzinfo=UTC) - timedelta(hours=12)
    # la veille : tout est à venir ; ensuite le match avancé à 01:00 est déjà commencé
    late_now = datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=2)
    first = await service.predict_day(sessions, day, now=now)
    assert first["published"] == 2 and first["errors"] == [] and first["skipped_started"] == 0
    second = await service.predict_day(sessions, day, now=late_now)
    # le match de 15 h est déjà pronostiqué ; celui de 01 h a commencé : rien de nouveau
    assert second["published"] == 0
    assert (second["skipped_existing"], second["skipped_started"]) == (1, 1)
    async with sessions() as session:
        statuses = {p.status for p in (await session.execute(select(Prediction))).scalars()}
        assert statuses == {"provisional"}
        assert (await ledger.verify(session)).ok


def test_as_of_parsing() -> None:
    assert parse_as_of("2025-01-12") == datetime(2025, 1, 13, tzinfo=UTC)  # fin de la veille
    assert parse_as_of("2025-01-12T18:30:00") == datetime(2025, 1, 12, 18, 30, tzinfo=UTC)
    assert parse_as_of("2025-01-12T18:30:00Z") == datetime(2025, 1, 12, 18, 30, tzinfo=UTC)
    assert parse_as_of("2025-01-12T20:30:00+02:00") == datetime(2025, 1, 12, 18, 30, tzinfo=UTC)
    now = datetime(2026, 5, 1, 8, tzinfo=UTC)
    assert parse_as_of(None, now) == now


async def test_text_rendering_is_french_and_analytical(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth, limit=1)
        text = render_text((await service.compute(session, targets[0], AS_OF)).output)
    for expected in ("1N2", "Double chance", "Score le plus probable", "Confiance",
                     "Qualité des données", "Pourquoi"):  # fmt: skip
        assert expected in text
    assert "%" in text and "pari" not in text.lower() and "cote" not in text.lower()


def test_engine_code_hash_is_stable() -> None:
    assert engine_code_hash() == engine_code_hash() and len(engine_code_hash()) == 64


def test_engine_code_hash_covers_numeric_library_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    """Une autre version de numpy, pandas, scikit-learn ou scipy = une autre version de modèle."""
    installed = library_versions()
    assert set(installed) == {"numpy", "pandas", "scikit-learn", "scipy"}
    assert all(installed.values())
    before = engine_code_hash()
    for name in installed:
        monkeypatch.setattr(codehash, "library_versions", lambda n=name: {**installed, n: "0.0.1"})
        assert engine_code_hash() != before, name
    monkeypatch.setattr(codehash, "library_versions", lambda: dict(installed))
    assert engine_code_hash() == before


async def test_one_live_prediction_per_fixture_without_supersede(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    """Pas de « meilleur de N » : un second pronostic exige un supersede motivé."""
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth, limit=1)
        first = await service.compute(session, targets[0], AS_OF - timedelta(days=1))
        await service.publish(session, first, now=AS_OF)
        later = await service.compute(session, targets[0], AS_OF)
        with pytest.raises(service.PublishConflict, match="déjà un pronostic publié"):
            await service.publish(session, later, now=AS_OF + timedelta(hours=1))
        # une fois annulé, le match peut être pronostiqué de nouveau
        await ledger.append_cancel(session, 1, "erreur de données", now=AS_OF)
        await service.publish(session, later, now=AS_OF + timedelta(hours=2))
        assert await session.scalar(select(func.count()).select_from(LedgerEntry)) == 3
        assert (await ledger.verify(session)).ok


async def test_supersede_of_identical_prediction_is_an_error(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth, limit=1)
        computed = await service.compute(session, targets[0], AS_OF)
        first = await service.publish(session, computed, now=AS_OF)
        with pytest.raises(service.PublishConflict, match="rien à remplacer"):
            await service.publish(
                session, computed, supersede_seq=first.ledger_seq, reason="test", now=AS_OF
            )


async def test_publish_refuses_started_match_future_as_of_and_replay_is_flagged(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth, limit=1)
        kickoff = (await session.get(Fixture, targets[0])).kickoff_at  # type: ignore[union-attr]
        computed = await service.compute(session, targets[0], AS_OF)
        # as_of dans le futur par rapport à l'horloge
        with pytest.raises(service.PublishConflict, match="futur"):
            await service.publish(session, computed, now=AS_OF - timedelta(hours=1))
        # match commencé à l'horloge réelle : refusé, sauf rejeu explicite
        with pytest.raises(service.PublishConflict, match="a commencé"):
            await service.publish(session, computed, now=kickoff + timedelta(hours=1))
        replayed = await service.publish(
            session, computed, now=kickoff + timedelta(hours=1), replay=True
        )
        entry = await session.get(LedgerEntry, replayed.ledger_seq)
        assert entry is not None and entry.payload["replay"] is True
        assert (await ledger.verify(session)).ok


async def test_postponed_match_is_not_predicted_by_predict_day(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session, session.begin():
        _, targets = await _db(session, synth, limit=1)
        fixture = await session.get(Fixture, targets[0])
        assert fixture is not None
        fixture.status = "PST"
        day = fixture.kickoff_at.astimezone(UTC).date()
    counts = await service.predict_day(sessions, day, now=AS_OF)
    assert counts["published"] == 0 and counts["errors"] == []


async def test_ledger_never_writes_into_a_sealed_day(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    """Une ligne écrite après le scellement d'un jour ne peut pas être horodatée dans ce jour."""
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth, limit=2)
        a = await service.compute(session, targets[0], AS_OF)
        await service.publish(session, a, now=AS_OF)
        assert await ledger.seal_days(session, (AS_OF + timedelta(days=1)).date()) == 1
        b = await service.compute(session, targets[1], AS_OF)
        stale = AS_OF + timedelta(hours=2)  # horloge périmée : dans le jour déjà scellé
        published = await service.publish(session, b, now=stale)
        entry = await session.get(LedgerEntry, published.ledger_seq)
        assert entry is not None
        assert entry.created_at.astimezone(UTC).date() == (AS_OF + timedelta(days=1)).date()
        assert (await ledger.verify(session)).ok


async def test_republishing_a_cancelled_prediction_is_not_reported_as_published(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth, limit=1)
        computed = await service.compute(session, targets[0], AS_OF)
        first = await service.publish(session, computed, now=AS_OF)
        await ledger.append_cancel(session, first.ledger_seq, "erreur de données", now=AS_OF)
        with pytest.raises(service.PublishConflict, match="annulé ou remplacé"):
            await service.publish(session, computed, now=AS_OF)


async def test_replay_computation_is_never_published_live(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    """Un calcul fait en rejeu (absences estimées admises) exige --replay, même déjà publié."""
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        _, targets = await _db(session, synth, limit=1)
        computed = await service.compute(session, targets[0], AS_OF, replay=True)
        with pytest.raises(service.PublishConflict, match="rejeu"):
            await service.publish(session, computed, now=AS_OF)
        await service.publish(session, computed, now=AS_OF, replay=True)
        with pytest.raises(service.PublishConflict, match="rejeu"):
            await service.publish(session, computed, now=AS_OF)
