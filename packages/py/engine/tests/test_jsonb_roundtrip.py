"""Aller-retour JSONB : ce que PostgreSQL relit doit garder la même empreinte.

JSONB stocke les nombres en `numeric` : `-0.0` ressort `0.0`, et un flottant d'au moins 1e16
(écrit `1e+16` par Python) ressort sans exposant, donc relu comme un entier. Le JSON canonique
écrit ces nombres comme PostgreSQL les rendra, sinon `ledger verify` signalerait à tort un
pronostic, des variables ou une ligne du journal altérés.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from typing import Any

import numpy as np
from engine_db_support import load_reference
from engine_support import Synthetic
from sqlalchemy import bindparam, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_core.models import FeatureSnapshot, Fixture, LedgerEntry, ModelVersion, Prediction
from statpulse_engine import ledger
from statpulse_engine.features import save_snapshot
from statpulse_engine.hashing import canonical_hash, canonical_json

T0 = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)

# Flottants ordinaires d'un pronostic (probabilités, buts attendus, écarts), écrits tels quels
ORDINARY: dict[str, Any] = {
    "sum": 0.1 + 0.2,
    "third": 1 / 3,
    "small": 1e-7,
    "tiny": 1e-20,
    "subnormal": 5e-324,
    "two": 2.0,
    "negative": -0.25,
    "elo": 1523.4567891234,
    "near_limit": 9007199254740993.0,  # < 1e16 : Python l'écrit encore sans exposant
    "nested": [[0.5, 0.3, 0.2], {"x": 123456.789, "y": -1e-12}],
}
# Nombres que PostgreSQL ne rend pas à l'identique
SPECIAL: dict[str, Any] = {"negative_zero": -0.0, "big": 1e16, "huge": 1.7976931348623157e308}
TRICKY = {**ORDINARY, **SPECIAL, "list": [-0.0, 1e16, 0.1]}


def _flat(value: Any) -> list[float | int]:
    if isinstance(value, dict):
        return [x for k in sorted(value) for x in _flat(value[k])]
    if isinstance(value, list):
        return [x for v in value for x in _flat(v)]
    return [value]


def test_ordinary_floats_keep_their_usual_json_form() -> None:
    """Rien ne change pour les nombres que PostgreSQL rend tels quels (empreintes inchangées)."""
    assert canonical_json(ORDINARY) == json.dumps(
        ORDINARY, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def test_special_floats_are_written_as_postgresql_returns_them() -> None:
    assert canonical_json(-0.0) == canonical_json(0.0) == "0.0"
    assert canonical_json(1e16) == "10000000000000000"
    assert canonical_json(1.7976931348623157e308) == "17976931348623157" + "0" * 292
    assert canonical_json([-1e16]) == "[-10000000000000000]"
    assert canonical_json({"a": (-0.0, 2.5)}) == '{"a":[0.0,2.5]}'
    # numpy.float64 (sous-classe de float) arrive aussi jusqu'ici
    assert canonical_json([np.float64(-0.0), np.float64(1e16)]) == "[0.0,10000000000000000]"
    assert canonical_json(np.float64(0.25)) == "0.25"


def test_non_text_keys_are_sorted_as_text() -> None:
    """JSONB rend des clés textuelles, triées comme du texte."""
    assert canonical_json({1: "a", 10: "b", 2: "c"}) == '{"1":"a","10":"b","2":"c"}'
    assert canonical_json({True: 1, None: 2, 0.5: 3}) == '{"0.5":3,"null":2,"true":1}'
    assert canonical_json({-0.0: 1}) == json.dumps({-0.0: 1}).replace(" ", "")


async def test_postgresql_jsonb_keeps_values_and_hash(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    stmt = text("SELECT CAST(:v AS jsonb) AS v").bindparams(bindparam("v", type_=JSONB))
    async with engine.connect() as conn:
        back = (await conn.execute(stmt.columns(v=JSONB), {"v": TRICKY})).scalar_one()
        keyed = {1: "a", 10: "b", 2: "c", -0.0: "d"}
        keys = (await conn.execute(stmt.columns(v=JSONB), {"v": keyed})).scalar_one()
    assert canonical_hash(keys) == canonical_hash(keyed)
    assert canonical_hash(back) == canonical_hash(TRICKY)
    assert canonical_json(back) == canonical_json(TRICKY)
    # mêmes flottants au bit près, sauf le signe de zéro que `numeric` ne garde pas (un grand
    # flottant relu comme entier redonne le même flottant)
    for original, value in zip(_flat(TRICKY), _flat(back), strict=True):
        assert float(value) == original, (original, value)
    assert math.copysign(1.0, back["negative_zero"]) == 1.0


async def test_published_content_verifies_after_a_fresh_read(
    migrated: tuple[AsyncEngine, str], synth: Synthetic
) -> None:
    """Pronostic, variables figées et ligne du journal relus d'une nouvelle session."""
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        teams = list(ref.team_ids.values())
        mv = ModelVersion(
            model_version="T-1",
            config={"alpha": 1e-3, "half_life": 200, "weight": 0.576},
            config_hash=ledger.config_digest({"alpha": 1e-3, "half_life": 200, "weight": 0.576}),
            code_hash="d" * 64,
            training_period={},
        )
        session.add(mv)
        fixture = Fixture(
            api_sports_id=990,
            competition_id=ref.competition_ids["SYN1"],
            season_id=ref.season_ids[("SYN1", 2024)],
            kickoff_at=datetime(2026, 2, 1, 15, tzinfo=UTC),
            status="NS",
            home_team_id=teams[0],
            away_team_id=teams[1],
        )
        session.add(fixture)
        await session.flush()
        snap = await save_snapshot(session, fixture.id, T0, {"features": TRICKY})
        output = {"values": TRICKY, "features_hash": snap.features_hash}
        prediction = Prediction(
            fixture_id=fixture.id,
            model_version_id=mv.id,
            feature_snapshot_id=snap.id,
            as_of=T0,
            status="provisional",
            p_home=1 / 3,
            p_draw=0.1 + 0.2,
            p_away=1 - 1 / 3 - (0.1 + 0.2),
            output=output,
            output_hash=canonical_hash(output),
        )
        session.add(prediction)
        await session.flush()
        snapshot = await session.get(FeatureSnapshot, snap.id)
        assert snapshot is not None
        payload = {**ledger.publish_payload(prediction, mv, snapshot), "extra": TRICKY}
        await ledger.append_publish(session, prediction, payload, now=T0)

    async with AsyncSession(engine) as session:  # rien en mémoire : tout est relu de la base
        stored = (await session.execute(select(Prediction))).scalar_one()
        assert canonical_hash(stored.output) == stored.output_hash
        features = (await session.execute(select(FeatureSnapshot))).scalar_one()
        assert canonical_hash(features.features) == features.features_hash
        row = (await session.execute(select(LedgerEntry))).scalar_one()
        assert row.payload["extra"]["sum"] == 0.1 + 0.2
        report = await ledger.verify(session)
    assert report.ok and report.checked == 1, report
