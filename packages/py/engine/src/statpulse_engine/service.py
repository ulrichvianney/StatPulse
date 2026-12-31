"""Calcul et publication d'un pronostic : variables, modèle C, explications, journal.

`compute` ne modifie rien. `publish` écrit, dans la transaction de l'appelant : le modèle
(`model_versions`), les variables figées (`feature_snapshots`), le pronostic (`predictions`)
et une ligne du journal immuable. Publier deux fois le même calcul est sans effet.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from statpulse_core import clock as app_clock
from statpulse_core import reference
from statpulse_core.models import (
    FeatureSnapshot,
    Fixture,
    LedgerEntry,
    ModelVersion,
    Player,
    Prediction,
    Team,
)
from statpulse_engine import ledger
from statpulse_engine.codehash import engine_code_hash, library_versions
from statpulse_engine.confidence import CONFIDENCE_RULE_VERSION
from statpulse_engine.config import CONFIG_C, ModelConfig
from statpulse_engine.contracts import MatchPrediction
from statpulse_engine.explain import AbsentPlayer, Explainer, Explanation
from statpulse_engine.features import (
    FeatureError,
    as_utc,
    build_features,
    save_snapshot,
)
from statpulse_engine.hashing import canonical_hash, canonical_json
from statpulse_engine.ledger import (
    LedgerError,
    append_publish,
    append_supersede,
    seal_days,
)
from statpulse_engine.predictor import EngineError, Predictor

logger = logging.getLogger(__name__)
OUTPUT_SCHEMA_VERSION = 1
SCHEDULED = ("NS", "TBD")  # statuts d'un match à venir (ni reporté, ni annulé, ni commencé)
# Démo : l'heure est simulée dans le passé, les matchs joués depuis étaient alors programmés
DEMO_PLAYABLE = (*SCHEDULED, "FT", "AET", "PEN")


def _reference_metrics() -> dict[str, Any] | None:
    """Résumé du backtest de référence ; fichier absent : métriques vides, publication maintenue."""
    try:
        return reference.model_metrics()
    except reference.ReferenceMissing:
        logger.warning("fichier de référence du backtest introuvable : backtest_metrics vide")
        return None


class PublishConflict(Exception):
    """Un pronostic différent existe déjà pour ce match, ce modèle et cet `as_of`."""


@dataclass
class Computed:
    fixture_id: int
    as_of: datetime
    config: ModelConfig
    prediction: MatchPrediction
    explanation: Explanation
    snapshot: dict[str, Any]
    output: dict[str, Any]
    output_hash: str
    replay: bool = False  # absences estimées autorisées : publiable seulement en rejeu


@dataclass(frozen=True)
class Published:
    prediction_id: int
    ledger_seq: int
    output_hash: str
    model_version: str
    already_published: bool


def _plain(value: Any) -> Any:
    """Structure JSON pure (tuples -> listes, datetimes -> texte) : ce que JSONB relira."""
    return json.loads(canonical_json(value))


async def compute(
    session: AsyncSession,
    fixture_id: int,
    as_of: datetime,
    config: ModelConfig = CONFIG_C,
    *,
    replay: bool = False,
) -> Computed:
    """Calcule un pronostic ; `replay=True` (rejeu, backtest, démo) admet les absences estimées."""
    as_of = as_utc(as_of)
    fs = await build_features(session, [fixture_id], as_of, replay=replay)
    fixture = fs.fixtures[0]
    prediction = Predictor(config).fit(fs.history, fs.as_of).predict(fs.fixtures)[0]
    explainer = Explainer.fit(fs.history, fs.as_of, fs.fixtures, config)

    snapshot = fs.snapshots[fixture_id]
    team_names = dict(
        (
            await session.execute(
                select(Team.internal_key, Team.name).where(
                    Team.internal_key.in_([fixture.home, fixture.away])
                )
            )
        ).all()
    )
    absent = await _absent_players(session, snapshot)
    explanation = explainer.explain(fixture, absent_players=absent, team_names=team_names)

    output = _plain(
        {
            "schema_version": OUTPUT_SCHEMA_VERSION,
            "fixture": {
                "id": fixture_id,
                "kickoff": fixture.kickoff,
                "home": {"key": fixture.home, "name": team_names.get(fixture.home)},
                "away": {"key": fixture.away, "name": team_names.get(fixture.away)},
                "neutral": fixture.neutral,
            },
            "as_of": as_of,
            "model_version": prediction.model_version,
            "config_hash": prediction.config_hash,
            "confidence_rule": CONFIDENCE_RULE_VERSION,
            "prediction": asdict(prediction),
            "explanation": asdict(explanation),
            "features_hash": canonical_hash(snapshot),
        }
    )
    return Computed(
        fixture_id,
        as_of,
        config,
        prediction,
        explanation,
        snapshot,
        output,
        canonical_hash(output),
        replay,
    )


async def _absent_players(
    session: AsyncSession, snapshot: dict[str, Any]
) -> dict[str, list[AbsentPlayer]]:
    ids = {
        p["player_id"] for side in ("home", "away") for p in snapshot["absences"][side]["players"]
    }
    names: dict[int, str] = {}
    if ids:
        names = dict(
            (await session.execute(select(Player.id, Player.name).where(Player.id.in_(ids)))).all()
        )
    return {
        side: [
            AbsentPlayer(
                player_id=p["player_id"],
                type=p["type"],
                position_group=p["position_group"],
                min_share=p["min_share"],
                ga_share=p["ga_share"],
                name=names.get(p["player_id"]),
            )
            for p in snapshot["absences"][side]["players"]
        ]
        for side in ("home", "away")
    }


async def ensure_model_version(session: AsyncSession, config: ModelConfig) -> ModelVersion:
    config_hash, code_hash = config.config_hash(), engine_code_hash()
    found = (
        await session.execute(
            select(ModelVersion).where(
                ModelVersion.config_hash == config_hash, ModelVersion.code_hash == code_hash
            )
        )
    ).scalar_one_or_none()
    if found:
        return found
    mv = ModelVersion(
        model_version=config.model_version,
        config=json.loads(config.canonical()),
        config_hash=config_hash,
        code_hash=code_hash,
        training_period={
            "goal_window_days": config.goals.window_days,
            "elo_map_start": config.elo.map_start.date().isoformat(),
            "elo_map_end": config.elo.map_end.date().isoformat(),
            "retrained": "à chaque pronostic, sur les matchs terminés avant as_of",
            # versions couvertes par `code_hash` (lisibles ici)
            "libraries": library_versions(),
        },
        backtest_metrics=_reference_metrics() if config.name == "C" else None,
    )
    session.add(mv)
    await session.flush()
    return mv


async def publish(
    session: AsyncSession,
    computed: Computed,
    *,
    status: str = "provisional",
    supersede_seq: int | None = None,
    reason: str | None = None,
    now: datetime | None = None,
    replay: bool = False,
) -> Published:
    """Publie un pronostic dans le journal (idempotent ; une seule ligne vivante par match).

    Sans `now`, l'horloge réelle est lue à chaque appel. Un pronostic ne peut être publié que
    pour un match programmé, avant son coup d'envoi, avec un `as_of` qui n'est pas dans le
    futur. `replay=True` lève la garde du coup d'envoi pour rejouer un match passé
    (acceptation, tests) : la ligne porte alors `"replay": true` dans le journal.
    """
    demo = await ledger.chain_mode(session) == "demo"
    # avant tout, y compris la branche « déjà publié » ; en démo, les absences estimées sont
    # la règle (données passées backfillées) et la chaîne est séparée de la production
    if computed.replay and not replay and not demo:
        raise PublishConflict(
            "pronostic calculé en rejeu (absences estimées) : publiable seulement avec --replay"
        )
    await ledger.lock(session)  # sérialise les publications ; les contrôles suivants sont sûrs
    clock = now or app_clock.now()  # lue sous verrou, comme l'horodatage du journal
    if supersede_seq is not None:  # refuser avant d'écrire quoi que ce soit
        await ledger.require_target(session, supersede_seq, reason or "", computed.fixture_id)
    mv = await ensure_model_version(session, computed.config)
    existing = (
        await session.execute(
            select(Prediction).where(
                Prediction.fixture_id == computed.fixture_id,
                Prediction.model_version_id == mv.id,
                Prediction.as_of == computed.as_of,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.output_hash != computed.output_hash:
            raise PublishConflict(
                f"un pronostic différent existe déjà pour le match {computed.fixture_id} "
                f"(modèle {mv.model_version}, as_of {computed.as_of.isoformat()}) : "
                "corriger par une ligne supersede avec un autre as_of ou une autre version"
            )
        entry = (
            (
                await session.execute(
                    select(LedgerEntry.seq).where(LedgerEntry.prediction_id == existing.id)
                )
            )
            .scalars()
            .first()
        )
        if entry is None:
            raise LedgerError(f"le pronostic {existing.id} n'a pas de ligne dans le journal")
        if supersede_seq is not None:
            raise PublishConflict(
                "ce pronostic existe déjà à l'identique : rien à remplacer (--supersede ignoré)"
            )
        corrected = (
            (
                await session.execute(
                    select(LedgerEntry.seq).where(LedgerEntry.references_seq == entry)
                )
            )
            .scalars()
            .first()
        )
        if corrected is not None:
            raise PublishConflict(
                f"ce pronostic (ligne {entry}) a été annulé ou remplacé : "
                "republier avec un autre as_of"
            )
        return Published(existing.id, entry, existing.output_hash, mv.model_version, True)

    if computed.as_of > clock:
        raise PublishConflict("as_of est dans le futur : un pronostic ne peut pas être antidaté")
    fixture = await session.get(Fixture, computed.fixture_id)
    if fixture is None:
        raise PublishConflict(f"match {computed.fixture_id} introuvable")
    # en démo, un match aujourd'hui terminé était « programmé » à l'heure simulée
    playable = DEMO_PLAYABLE if demo else SCHEDULED
    if not replay and (fixture.kickoff_at <= clock or fixture.status not in playable):
        raise PublishConflict(
            f"le match {computed.fixture_id} a commencé ou n'est pas programmé : "
            "on ne publie que des pronostics d'avant-match (--replay pour un rejeu explicite)"
        )
    if supersede_seq is None:
        alive = await alive_entry(session, computed.fixture_id, mv.config_hash)
        if alive is not None:
            raise PublishConflict(
                f"le match {computed.fixture_id} a déjà un pronostic publié (ligne {alive}) : "
                "utiliser --supersede avec un motif, ou annuler la ligne"
            )

    async with session.begin_nested():  # tout ou rien, même si l'appelant rattrape l'erreur
        stored = await save_snapshot(
            session, computed.fixture_id, computed.as_of, computed.snapshot
        )
        p = computed.prediction
        prediction = Prediction(
            fixture_id=computed.fixture_id,
            model_version_id=mv.id,
            feature_snapshot_id=stored.id,
            as_of=computed.as_of,
            status=status,
            p_home=p.p_home,
            p_draw=p.p_draw,
            p_away=p.p_away,
            output=computed.output,
            output_hash=computed.output_hash,
        )
        session.add(prediction)
        await session.flush()
        snapshot_row = await session.get(FeatureSnapshot, stored.id)
        if snapshot_row is None:  # pragma: no cover - écrit juste au-dessus
            raise LedgerError("variables figées introuvables après écriture")
        payload = ledger.publish_payload(prediction, mv, snapshot_row, replay=replay)
        if supersede_seq is None:
            ledger_row = await append_publish(session, prediction, payload, now)
        else:
            ledger_row = await append_supersede(
                session, supersede_seq, prediction, payload, reason or "", now
            )
        await seal_days(session, clock.date())
    return Published(prediction.id, ledger_row.seq, computed.output_hash, mv.model_version, False)


async def predict_day(
    sessions: async_sessionmaker[AsyncSession],
    day: date,
    *,
    now: datetime | None = None,
    config: ModelConfig = CONFIG_C,
) -> dict[str, Any]:
    """Pronostics « J-1 » : publie en `provisional` les matchs du jour UTC `day` à venir.

    Les matchs déjà pronostiqués pour ce modèle sont ignorés (un pronostic J-1 est publié
    une seule fois). Une erreur sur un match n'empêche pas les autres.
    """
    explicit_now = now  # sans horloge imposée, publish lit l'heure réelle à chaque match
    now = now or app_clock.now()
    start = datetime.combine(day, datetime.min.time(), tzinfo=UTC)
    counts: dict[str, Any] = {"published": 0, "skipped_existing": 0, "skipped_started": 0}
    errors: list[str] = []
    async with sessions() as session:
        demo = await ledger.chain_mode(session) == "demo"
        rows = (
            await session.execute(
                select(Fixture.id, Fixture.kickoff_at)
                .where(
                    Fixture.kickoff_at >= start,
                    Fixture.kickoff_at < start + timedelta(days=1),
                    Fixture.status.in_(DEMO_PLAYABLE if demo else SCHEDULED),
                )
                .order_by(Fixture.kickoff_at, Fixture.id)
            )
        ).all()
    for fixture_id, kickoff in rows:
        if kickoff <= now:
            counts["skipped_started"] += 1
            continue
        try:
            async with sessions() as session, session.begin():
                already = await _already_predicted(session, fixture_id, config)
                if already:
                    counts["skipped_existing"] += 1
                    continue
                # démo : absences backfillées (estimées) admises, chaîne séparée
                computed = await compute(session, fixture_id, now, config, replay=demo)
                await publish(session, computed, status="provisional", now=explicit_now)
                counts["published"] += 1
        except (FeatureError, EngineError, PublishConflict, LedgerError, IntegrityError) as exc:
            errors.append(f"{fixture_id}: {exc}")
    counts["errors"] = errors
    return counts


async def alive_entry(session: AsyncSession, fixture_id: int, config_hash: str) -> int | None:
    """Ligne `publish`/`supersede` d'un match pour cette configuration, ni annulée ni remplacée."""
    later = aliased(LedgerEntry)
    stmt = (
        select(LedgerEntry.seq)
        .join(Prediction, Prediction.id == LedgerEntry.prediction_id)
        .join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
        .where(
            Prediction.fixture_id == fixture_id,
            ModelVersion.config_hash == config_hash,
            LedgerEntry.entry_type.in_(("publish", "supersede")),
            ~exists().where(later.references_seq == LedgerEntry.seq),
        )
        .limit(1)
    )
    return (await session.execute(stmt)).scalars().first()


async def _already_predicted(session: AsyncSession, fixture_id: int, config: ModelConfig) -> bool:
    stmt = (
        select(Prediction.id)
        .join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
        .where(
            Prediction.fixture_id == fixture_id, ModelVersion.config_hash == config.config_hash()
        )
        .limit(1)
    )
    return (await session.execute(stmt)).first() is not None
