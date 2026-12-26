"""Journal immuable (règle 3) : chaîne de hashes, refus d'UPDATE/DELETE, détection d'altération."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from engine_db_support import load_reference
from engine_support import Synthetic
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_core.models import (
    GENESIS_HASH,
    FeatureSnapshot,
    Fixture,
    LedgerDailyHash,
    LedgerEntry,
    ModelVersion,
    Prediction,
)
from statpulse_engine import ledger
from statpulse_engine.features import save_snapshot
from statpulse_engine.hashing import canonical_hash

T0 = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)


async def _predictions(session: AsyncSession, synth: Synthetic, n: int) -> list[Prediction]:
    """`n` pronostics minimaux (contenu arbitraire) pour alimenter le journal."""
    ref = await load_reference(session, synth)
    teams = list(ref.team_ids.values())
    mv = ModelVersion(
        model_version="T-1",
        config={},
        config_hash=ledger.config_digest({}),
        code_hash="d" * 64,
        training_period={},
    )
    session.add(mv)
    await session.flush()
    out = []
    for i in range(n):
        fixture = Fixture(
            api_sports_id=900 + i,
            competition_id=ref.competition_ids["SYN1"],
            season_id=ref.season_ids[("SYN1", 2024)],
            kickoff_at=datetime(2026, 2, 1, 15, tzinfo=UTC),
            status="NS",
            home_team_id=teams[0],
            away_team_id=teams[1 + i],
        )
        session.add(fixture)
        await session.flush()
        snap = await save_snapshot(session, fixture.id, T0, {"i": i})
        output = {"n": i, "p": [0.5, 0.3, 0.2], "features_hash": snap.features_hash}
        prediction = Prediction(
            fixture_id=fixture.id,
            model_version_id=mv.id,
            feature_snapshot_id=snap.id,
            as_of=T0,
            status="provisional",
            p_home=0.5,
            p_draw=0.3,
            p_away=0.2,
            output=output,
            output_hash=canonical_hash(output),
        )
        session.add(prediction)
        await session.flush()
        out.append(prediction)
    return out


async def _payload(session: AsyncSession, prediction: Prediction) -> dict[str, Any]:
    model = await session.get(ModelVersion, prediction.model_version_id)
    snapshot = await session.get(FeatureSnapshot, prediction.feature_snapshot_id)
    assert model is not None and snapshot is not None
    return ledger.publish_payload(prediction, model, snapshot)


async def _publish(session: AsyncSession, preds: list[Prediction], times: list[datetime]) -> None:
    for prediction, when in zip(preds, times, strict=True):
        await ledger.append_publish(
            session, prediction, await _payload(session, prediction), now=when
        )


async def _bypass(engine: AsyncEngine, table: str, sql: str, **params: Any) -> None:
    """Contourne le trigger (réservé aux tests : simule une altération hors application)."""
    async with engine.begin() as conn:
        await conn.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER USER"))
        await conn.execute(text(sql), params)
        await conn.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER USER"))


async def test_chain_is_linked_and_verifiable(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        preds = await _predictions(session, synth, 3)
        await _publish(session, preds, [T0, T0.replace(hour=11), T0.replace(hour=12)])
        rows = (
            (await session.execute(select(LedgerEntry).order_by(LedgerEntry.seq))).scalars().all()
        )
        assert [r.seq for r in rows] == [1, 2, 3]
        assert rows[0].prev_hash == GENESIS_HASH
        assert rows[1].prev_hash == rows[0].hash and rows[2].prev_hash == rows[1].hash
        assert len({r.hash for r in rows}) == 3
        report = await ledger.verify(session)
    assert report.ok and report.checked == 3 and report.first_break_seq is None


async def test_empty_journal_is_valid(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session:
        report = await ledger.verify(session)
    assert report.ok and report.checked == 0


def test_hash_depends_on_content_and_previous_hash() -> None:
    args: dict[str, Any] = {
        "seq": 1, "entry_type": "publish", "prediction_id": 1, "references_seq": None,
        "reason": None, "payload": {"a": 1}, "created_at": T0, "prev_hash": GENESIS_HASH,
    }  # fmt: skip
    base = ledger.entry_hash(**args)
    assert base == ledger.entry_hash(**args)
    assert base != ledger.entry_hash(**{**args, "prev_hash": "1" * 64})
    assert base != ledger.entry_hash(**{**args, "payload": {"a": 2}})
    assert base != ledger.entry_hash(**{**args, "created_at": T0.replace(microsecond=1)})


@pytest.mark.parametrize(
    "table", ["predictions", "prediction_ledger", "ledger_daily_hashes", "feature_snapshots"]
)
async def test_tables_are_append_only(
    migrated: tuple[AsyncEngine, str], synth: Synthetic, table: str
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        preds = await _predictions(session, synth, 1)
        await _publish(session, preds, [T0])
        await ledger.seal_days(session, date(2026, 1, 2))
    updates = {
        "predictions": "UPDATE predictions SET p_home = 0.99",
        "prediction_ledger": "UPDATE prediction_ledger SET reason = 'x'",
        "ledger_daily_hashes": "UPDATE ledger_daily_hashes SET last_hash = 'x'",
        "feature_snapshots": "UPDATE feature_snapshots SET features_hash = 'x'",
    }
    for sql in (updates[table], f"DELETE FROM {table}", f"TRUNCATE {table} CASCADE"):
        with pytest.raises(DBAPIError, match="ajout seul"):
            async with engine.begin() as conn:
                await conn.execute(text(sql))
    async with AsyncSession(engine) as session:
        assert (await ledger.verify(session)).ok


async def test_verify_detects_altered_row(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        preds = await _predictions(session, synth, 3)
        await _publish(session, preds, [T0, T0.replace(hour=11), T0.replace(hour=12)])
    await _bypass(
        engine,
        "prediction_ledger",
        """UPDATE prediction_ledger SET payload = jsonb_set(payload, '{status}', '"final"')
           WHERE seq = 2""",
    )
    async with AsyncSession(engine) as session:
        report = await ledger.verify(session)
    assert not report.ok
    assert report.first_break_seq == 2 and report.checked == 1
    assert report.reason is not None and "altérée" in report.reason


async def test_verify_detects_altered_prediction(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        preds = await _predictions(session, synth, 2)
        await _publish(session, preds, [T0, T0.replace(hour=11)])
        second_id = preds[1].id
    await _bypass(
        engine, "predictions", "UPDATE predictions SET output = '{\"n\": 99}' WHERE id = :id",
        id=second_id,
    )  # fmt: skip
    async with AsyncSession(engine) as session:
        report = await ledger.verify(session)
    assert not report.ok and report.first_break_seq == 2
    assert report.reason is not None and "pronostic altéré" in report.reason


@pytest.mark.parametrize(
    ("table", "sql", "expected"),
    [
        # probabilités modifiées sans toucher au contenu haché du pronostic
        ("predictions", "UPDATE predictions SET p_home = 0.9 WHERE id = :id", "probabilities"),
        ("predictions", "UPDATE predictions SET status = 'final' WHERE id = :id", "status"),
        (
            "feature_snapshots",
            "UPDATE feature_snapshots SET features = '{\"i\": 42}'"
            " WHERE id = (SELECT feature_snapshot_id FROM predictions WHERE id = :id)",
            "variables altérées",
        ),
        (
            None,  # model_versions n'est pas en ajout seul : verify recontrôle son empreinte
            "UPDATE model_versions SET config = '{\"x\": 1}'"
            " WHERE id = (SELECT model_version_id FROM predictions WHERE id = :id)",
            "modèle altéré",
        ),
    ],
)
async def test_verify_detects_tampering_outside_the_ledger(
    migrated: tuple[AsyncEngine, str],
    synth: Synthetic,
    table: str | None,
    sql: str,
    expected: str,
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        preds = await _predictions(session, synth, 2)
        await _publish(session, preds, [T0, T0.replace(hour=11)])
        first_id = preds[0].id
        assert (await ledger.verify(session)).ok
    if table is None:
        async with engine.begin() as conn:
            await conn.execute(text(sql), {"id": first_id})
    else:
        await _bypass(engine, table, sql, id=first_id)
    async with AsyncSession(engine) as session:
        report = await ledger.verify(session)
    assert not report.ok and report.first_break_seq == 1
    assert report.reason is not None and expected in report.reason


async def test_verify_detects_deleted_and_forged_rows(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        preds = await _predictions(session, synth, 3)
        await _publish(session, preds, [T0, T0.replace(hour=11), T0.replace(hour=12)])
    await _bypass(engine, "prediction_ledger", "DELETE FROM prediction_ledger WHERE seq = 2")
    async with AsyncSession(engine) as session:
        report = await ledger.verify(session)
    assert not report.ok and report.first_break_seq == 3
    assert report.reason is not None and "numéro attendu 2" in report.reason


async def test_verify_detects_wrong_previous_hash(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        preds = await _predictions(session, synth, 2)
        await _publish(session, preds, [T0, T0.replace(hour=11)])
    await _bypass(engine, "prediction_ledger", "UPDATE prediction_ledger SET prev_hash = :h "
                  "WHERE seq = 2", h="f" * 64)  # fmt: skip
    async with AsyncSession(engine) as session:
        report = await ledger.verify(session)
    assert not report.ok and report.first_break_seq == 2
    assert report.reason is not None and "prev_hash" in report.reason


async def test_chain_cannot_fork(migrated: tuple[AsyncEngine, str], synth: Synthetic) -> None:
    """Deux lignes ne peuvent pas avoir le même prev_hash (contrainte unique)."""
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        preds = await _predictions(session, synth, 1)
        await _publish(session, preds, [T0])
        first_id = preds[0].id
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO prediction_ledger (seq, entry_type, prediction_id, payload,"
                    " created_at, prev_hash, hash) VALUES (2, 'publish', :p, '{}', now(), :g, :h)"
                ),
                {"p": first_id, "g": GENESIS_HASH, "h": "a" * 64},
            )


async def test_cancel_and_supersede_need_a_reason_and_a_target(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        preds = await _predictions(session, synth, 2)
        await _publish(session, preds[:1], [T0])
        with pytest.raises(ledger.LedgerError, match="motif"):
            await ledger.append_cancel(session, 1, "  ")
        with pytest.raises(ledger.LedgerError, match="introuvable"):
            await ledger.append_cancel(session, 42, "erreur de données")
        cancel = await ledger.append_cancel(session, 1, "match reporté", now=T0.replace(hour=11))
        assert (cancel.entry_type, cancel.references_seq, cancel.reason) == (
            "cancel", 1, "match reporté",
        )  # fmt: skip
        # une ligne déjà annulée ne peut ni l'être deux fois ni être remplacée
        with pytest.raises(ledger.LedgerError, match="déjà annulée"):
            await ledger.append_cancel(session, 1, "encore")
        with pytest.raises(ledger.LedgerError, match="déjà annulée"):
            await ledger.append_supersede(
                session, 1, preds[0], {"fixture_id": preds[0].fixture_id}, "x"
            )
        # une annulation n'est pas un pronostic : on ne la corrige pas
        with pytest.raises(ledger.LedgerError, match="pas un pronostic"):
            await ledger.append_cancel(session, 2, "annuler l'annulation")
        # un remplaçant doit porter sur le même match que la ligne remplacée
        await _publish(session, preds[1:], [T0.replace(hour=12)])  # ligne 3
        with pytest.raises(ledger.LedgerError, match="ne concerne pas le match"):
            await ledger.append_supersede(
                session, 3, preds[0], {"fixture_id": preds[0].fixture_id}, "mauvais match"
            )
        newer = Prediction(
            fixture_id=preds[1].fixture_id,
            model_version_id=preds[1].model_version_id,
            feature_snapshot_id=preds[1].feature_snapshot_id,
            as_of=T0.replace(hour=13),
            status="provisional",
            p_home=0.4,
            p_draw=0.3,
            p_away=0.3,
            output={"n": 99, "features_hash": preds[1].output["features_hash"]},
            output_hash=canonical_hash(
                {"n": 99, "features_hash": preds[1].output["features_hash"]}
            ),
        )
        session.add(newer)
        await session.flush()
        sup = await ledger.append_supersede(
            session,
            3,
            newer,
            await _payload(session, newer),
            "version corrigée",
            now=T0.replace(hour=14),
        )
        assert (sup.entry_type, sup.references_seq, sup.prediction_id) == (
            "supersede", 3, newer.id,
        )  # fmt: skip
        assert sup.payload["supersedes"] == 3
        assert (await ledger.verify(session)).ok
    # la forme des lignes est aussi garantie par la base : une annulation sans motif est refusée
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO prediction_ledger (seq, entry_type, references_seq, payload,"
                    " created_at, prev_hash, hash) VALUES (9, 'cancel', 1, '{}', now(), 'p', 'h')"
                )
            )


async def test_daily_hashes_seal_finished_days_only(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    engine, _ = migrated
    day2 = datetime(2026, 1, 2, 9, 0, tzinfo=UTC)
    async with AsyncSession(engine) as session, session.begin():
        preds = await _predictions(session, synth, 3)
        await _publish(session, preds, [T0, T0.replace(hour=22), day2])
        assert await ledger.seal_days(session, date(2026, 1, 2)) == 1  # le 2 n'est pas fini
        assert await ledger.seal_days(session, date(2026, 1, 2)) == 0  # idempotent
        assert await ledger.seal_days(session, date(2026, 1, 3)) == 1
        sealed = (
            (await session.execute(select(LedgerDailyHash).order_by(LedgerDailyHash.day)))
            .scalars()
            .all()
        )
        rows = {r.seq: r for r in (await session.execute(select(LedgerEntry))).scalars()}
        assert [(d.day, d.last_seq) for d in sealed] == [
            (date(2026, 1, 1), 2),
            (date(2026, 1, 2), 3),
        ]
        assert sealed[0].last_hash == rows[2].hash and sealed[1].last_hash == rows[3].hash
        report = await ledger.verify(session)
    assert report.ok and report.sealed_days_checked == 2
    await _bypass(engine, "ledger_daily_hashes", "UPDATE ledger_daily_hashes SET last_hash = :h "
                  "WHERE day = '2026-01-01'", h="e" * 64)  # fmt: skip
    async with AsyncSession(engine) as session:
        broken = await ledger.verify(session)
    assert not broken.ok and broken.reason is not None and "quotidien" in broken.reason
