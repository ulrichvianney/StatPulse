"""Journal immuable des pronostics (règle 3 de CLAUDE.md).

Chaque ligne contient le hash de la précédente :

    hash = sha256(JSON canonique de la ligne + prev_hash)

La ligne hachée contient : `seq`, `entry_type`, `prediction_id`, `references_seq`, `reason`,
`payload` et `created_at` (UTC, microsecondes). Jamais de mise à jour ni de suppression
(triggers PostgreSQL) : une correction est une ligne `cancel` ou `supersede` qui référence
l'ancienne et donne un motif. `verify` recalcule toute la chaîne.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.util import identity_key

from statpulse_core import clock
from statpulse_core.clock import Mode
from statpulse_core.models import (
    GENESIS_HASH,
    FeatureSnapshot,
    LedgerDailyHash,
    LedgerEntry,
    ModelVersion,
    Prediction,
)
from statpulse_engine.hashing import canonical_hash, canonical_json, sha256_hex

LEDGER_LOCK_KEY = 727_001  # verrou consultatif : une seule écriture à la fois dans la chaîne
DEMO_LEDGER_LOCK_KEY = 727_002  # chaîne démo : verrou distinct
# La chaîne démo part d'un autre genesis : elle ne peut pas passer pour la chaîne de production.
DEMO_GENESIS_HASH = sha256_hex("statpulse:demo:genesis")


async def chain_mode(session: AsyncSession) -> Mode:
    """Chaîne de la session : `demo` si `statpulse.mode = demo` (voir statpulse_core.db)."""
    cached = session.info.get("statpulse_chain_mode")
    if cached is None:
        value = (
            await session.execute(text("SELECT current_setting('statpulse.mode', true)"))
        ).scalar()
        cached = "demo" if value == "demo" else "normal"
        session.info["statpulse_chain_mode"] = cached
    return "demo" if cached == "demo" else "normal"


def genesis_hash(mode: Mode) -> str:
    return DEMO_GENESIS_HASH if mode == "demo" else GENESIS_HASH


BATCH = 5000


def format_ts(value: datetime) -> str:
    """Horodatage canonique : UTC, microsecondes, suffixe Z."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def entry_hash(
    *,
    seq: int,
    entry_type: str,
    prediction_id: int | None,
    references_seq: int | None,
    reason: str | None,
    payload: dict[str, Any],
    created_at: datetime,
    prev_hash: str,
) -> str:
    content = canonical_json(
        {
            "seq": seq,
            "entry_type": entry_type,
            "prediction_id": prediction_id,
            "references_seq": references_seq,
            "reason": reason,
            "payload": payload,
            "created_at": format_ts(created_at),
        }
    )
    return sha256_hex(content + prev_hash)


def _row_hash(row: LedgerEntry) -> str:
    return entry_hash(
        seq=row.seq,
        entry_type=row.entry_type,
        prediction_id=row.prediction_id,
        references_seq=row.references_seq,
        reason=row.reason,
        payload=row.payload,
        created_at=row.created_at,
        prev_hash=row.prev_hash,
    )


def publish_payload(
    prediction: Prediction, model: ModelVersion, snapshot: FeatureSnapshot, *, replay: bool = False
) -> dict[str, Any]:
    """Contenu haché d'une ligne `publish`/`supersede` : tout ce que `verify` recontrôle."""
    payload: dict[str, Any] = {
        "fixture_id": prediction.fixture_id,
        "model_version": model.model_version,
        "config_hash": model.config_hash,
        "code_hash": model.code_hash,
        "as_of": format_ts(prediction.as_of),
        "status": prediction.status,
        "feature_snapshot_id": snapshot.id,
        "feature_hash": snapshot.features_hash,
        "output_hash": prediction.output_hash,
        "probabilities": {
            "home": prediction.p_home,
            "draw": prediction.p_draw,
            "away": prediction.p_away,
        },
    }
    if replay:
        payload["replay"] = True
    return payload


def config_digest(config: dict[str, Any]) -> str:
    """Empreinte d'une configuration relue de `model_versions` (même forme que ModelConfig)."""
    return sha256_hex(json.dumps(config, sort_keys=True, separators=(",", ":")))


async def lock(session: AsyncSession) -> None:
    """Verrou consultatif de la chaîne, tenu jusqu'à la fin de la transaction (réentrant)."""
    key = DEMO_LEDGER_LOCK_KEY if await chain_mode(session) == "demo" else LEDGER_LOCK_KEY
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)").bindparams(k=key))


async def append(
    session: AsyncSession,
    *,
    entry_type: str,
    payload: dict[str, Any],
    prediction_id: int | None = None,
    references_seq: int | None = None,
    reason: str | None = None,
    now: datetime | None = None,
) -> LedgerEntry:
    """Ajoute une ligne à la fin de la chaîne (verrou consultatif pour la sérialiser).

    Sans `now`, l'horloge est lue ici, après la prise du verrou : une ligne n'est jamais
    horodatée avant son écriture réelle. L'horodatage ne remonte ni avant la dernière ligne ni
    dans un jour déjà scellé (`ledger_daily_hashes` est immuable).
    """
    await lock(session)
    last = (
        await session.execute(select(LedgerEntry).order_by(LedgerEntry.seq.desc()).limit(1))
    ).scalar_one_or_none()
    seq = 1 if last is None else last.seq + 1
    prev_hash = genesis_hash(await chain_mode(session)) if last is None else last.hash
    created_at = (now or clock.now()).astimezone(UTC)
    if last is not None and created_at < last.created_at:
        created_at = last.created_at  # l'horloge ne remonte jamais dans la chaîne
    last_sealed = (
        (await session.execute(select(LedgerDailyHash.day).order_by(LedgerDailyHash.day.desc())))
        .scalars()
        .first()
    )
    if last_sealed is not None:
        floor = datetime.combine(last_sealed + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
        created_at = max(created_at, floor)  # jamais dans un jour déjà scellé
    row = LedgerEntry(
        seq=seq,
        entry_type=entry_type,
        prediction_id=prediction_id,
        references_seq=references_seq,
        reason=reason,
        payload=payload,
        created_at=created_at,
        prev_hash=prev_hash,
        hash=entry_hash(
            seq=seq,
            entry_type=entry_type,
            prediction_id=prediction_id,
            references_seq=references_seq,
            reason=reason,
            payload=payload,
            created_at=created_at,
            prev_hash=prev_hash,
        ),
    )
    session.add(row)
    await session.flush()
    return row


async def append_publish(
    session: AsyncSession,
    prediction: Prediction,
    payload: dict[str, Any],
    now: datetime | None = None,
) -> LedgerEntry:
    return await append(
        session, entry_type="publish", payload=payload, prediction_id=prediction.id, now=now
    )


async def append_cancel(
    session: AsyncSession, seq: int, reason: str, now: datetime | None = None
) -> LedgerEntry:
    """Annule une ligne : nouvelle ligne `cancel` qui la référence, avec un motif."""
    await lock(session)
    await require_target(session, seq, reason)
    return await append(
        session,
        entry_type="cancel",
        payload={"cancels": seq},
        references_seq=seq,
        reason=reason,
        now=now,
    )


async def append_supersede(
    session: AsyncSession,
    seq: int,
    prediction: Prediction,
    payload: dict[str, Any],
    reason: str,
    now: datetime | None = None,
) -> LedgerEntry:
    """Remplace une ligne par un nouveau pronostic, avec un motif."""
    await lock(session)
    await require_target(session, seq, reason, fixture_id=prediction.fixture_id)
    return await append(
        session,
        entry_type="supersede",
        payload={**payload, "supersedes": seq},
        prediction_id=prediction.id,
        references_seq=seq,
        reason=reason,
        now=now,
    )


class LedgerError(Exception):
    pass


async def require_target(
    session: AsyncSession, seq: int, reason: str, fixture_id: int | None = None
) -> None:
    """Vérifie qu'une ligne peut être corrigée (à appeler sous `lock`).

    La cible doit exister, être un pronostic publié (`publish` ou `supersede`), ne pas avoir
    déjà été annulée ou remplacée, et porter sur le même match que le remplaçant s'il y en a un.
    """
    if not reason.strip():
        raise LedgerError("un motif est obligatoire pour corriger le journal")
    target = await session.get(LedgerEntry, seq)
    if target is None:
        raise LedgerError(f"ligne {seq} introuvable dans le journal")
    if target.entry_type not in ("publish", "supersede"):
        raise LedgerError(f"la ligne {seq} n'est pas un pronostic publié ({target.entry_type})")
    done = (
        (await session.execute(select(LedgerEntry.seq).where(LedgerEntry.references_seq == seq)))
        .scalars()
        .first()
    )
    if done is not None:
        raise LedgerError(f"la ligne {seq} est déjà annulée ou remplacée (ligne {done})")
    if fixture_id is not None and target.payload.get("fixture_id") != fixture_id:
        raise LedgerError(f"la ligne {seq} ne concerne pas le match {fixture_id}")


@dataclass(frozen=True)
class VerifyReport:
    ok: bool
    checked: int
    first_break_seq: int | None = None
    reason: str | None = None
    sealed_days_checked: int = 0


async def verify(session: AsyncSession) -> VerifyReport:
    """Recalcule toute la chaîne ; signale la première rupture.

    Contrôles : numéros contigus, `prev_hash` égal au hash précédent (genesis pour la première
    ligne), hash recalculé égal au hash stocké, références valides, pronostic référencé
    présent et conforme au contenu haché, hashes quotidiens égaux au dernier hash du jour.
    """
    expected_seq, prev_hash, checked = 1, genesis_hash(await chain_mode(session)), 0
    published: set[int] = set()  # pronostics déjà référencés par une ligne
    preexisting = set(session.identity_map.values())  # objets de l'appelant : jamais détachés
    loaded: list[Any] = []
    last_per_day: dict[date, tuple[int, str]] = {}
    after = 0
    while True:
        rows = (
            (
                await session.execute(
                    select(LedgerEntry)
                    .where(LedgerEntry.seq > after)
                    .order_by(LedgerEntry.seq)
                    .limit(BATCH)
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            break
        for row in rows:
            problem = await _check_row(session, row, expected_seq, prev_hash, published, loaded)
            if problem:
                return VerifyReport(False, checked, row.seq, problem)
            last_per_day[row.created_at.astimezone(UTC).date()] = (row.seq, row.hash)
            expected_seq, prev_hash, checked, after = row.seq + 1, row.hash, checked + 1, row.seq
        # mémoire bornée : détache seulement ce que verify a lui-même chargé
        for obj in [r for r in rows if r not in preexisting] + loaded:
            session.expunge(obj)
        loaded.clear()
    sealed = (
        await session.execute(select(LedgerDailyHash).order_by(LedgerDailyHash.day))
    ).scalars()
    days = 0
    for day_row in sealed:
        days += 1
        expected = last_per_day.get(day_row.day)
        if expected is None or expected != (day_row.last_seq, day_row.last_hash):
            return VerifyReport(
                False,
                checked,
                day_row.last_seq,
                f"le hash quotidien du {day_row.day} ne correspond plus au journal",
                days,
            )
    return VerifyReport(True, checked, sealed_days_checked=days)


async def _check_row(
    session: AsyncSession,
    row: LedgerEntry,
    expected_seq: int,
    prev_hash: str,
    published: set[int],
    loaded: list[Any],
) -> str | None:
    if row.seq != expected_seq:
        return f"numéro attendu {expected_seq}, trouvé {row.seq} (ligne manquante ou insérée)"
    if row.prev_hash != prev_hash:
        return "prev_hash différent du hash de la ligne précédente"
    if _row_hash(row) != row.hash:
        return "le hash recalculé ne correspond pas au hash stocké (ligne altérée)"
    if row.references_seq is not None and row.references_seq >= row.seq:
        return "référence vers une ligne qui n'est pas antérieure"
    if row.prediction_id is not None:
        if row.prediction_id in published:
            return "pronostic déjà référencé par une autre ligne du journal"
        published.add(row.prediction_id)
        return await _check_prediction(session, row, loaded)
    return None


async def _get(session: AsyncSession, cls: Any, pk: int | None, loaded: list[Any]) -> Any:
    """`session.get` qui note les objets chargés par verify (pour les détacher ensuite)."""
    if pk is None:
        return None
    before = identity_key(cls, pk) in session.identity_map
    obj = await session.get(cls, pk)
    if obj is not None and not before:
        loaded.append(obj)
    return obj


async def _check_prediction(
    session: AsyncSession, row: LedgerEntry, loaded: list[Any]
) -> str | None:
    """Le pronostic, ses variables figées et sa version de modèle sont-ils ceux du journal ?"""
    prediction = await _get(session, Prediction, row.prediction_id, loaded)
    if prediction is None:
        return "pronostic référencé introuvable"
    if canonical_hash(prediction.output) != prediction.output_hash:
        return "le contenu du pronostic ne correspond plus à son empreinte (pronostic altéré)"
    snapshot = await _get(session, FeatureSnapshot, prediction.feature_snapshot_id, loaded)
    if snapshot is None:
        return "variables figées du pronostic introuvables"
    if canonical_hash(snapshot.features) != snapshot.features_hash:
        return "les variables figées ne correspondent plus à leur empreinte (variables altérées)"
    model = await _get(session, ModelVersion, prediction.model_version_id, loaded)
    if model is None:
        return "version de modèle du pronostic introuvable"
    if config_digest(model.config) != model.config_hash:
        return "la configuration du modèle ne correspond plus à son empreinte (modèle altéré)"
    expected = publish_payload(prediction, model, snapshot, replay=bool(row.payload.get("replay")))
    payload = {k: row.payload.get(k) for k in expected}
    if payload != expected:
        diff = sorted(k for k in expected if payload[k] != expected[k])
        return "le pronostic ne correspond pas à la ligne du journal (" + ", ".join(diff) + ")"
    if prediction.output.get("features_hash") != snapshot.features_hash:
        return "le pronostic ne référence pas les variables figées publiées"
    return None


async def seal_days(session: AsyncSession, today: date | None = None) -> int:
    """Écrit le hash de la dernière ligne de chaque jour UTC écoulé (idempotent).

    Un jour n'est scellé qu'une fois terminé : le dernier hash du jour ne bouge plus.
    """
    await lock(session)
    limit = datetime.combine(today or clock.now().date(), datetime.min.time(), tzinfo=UTC)
    rows = (
        await session.execute(
            text(
                "SELECT DISTINCT ON (day) day, seq, hash FROM ("
                " SELECT (created_at AT TIME ZONE 'UTC')::date AS day, seq, hash"
                " FROM prediction_ledger WHERE created_at < :limit) t"
                " ORDER BY day, seq DESC"
            ).bindparams(limit=limit)
        )
    ).all()
    sealed = 0
    for day, seq, hash_ in rows:
        stmt = (
            insert(LedgerDailyHash)
            .values(day=day, last_seq=seq, last_hash=hash_)
            .on_conflict_do_nothing(index_elements=["day"])
        )
        result = await session.execute(stmt)
        sealed += int(result.rowcount or 0)  # type: ignore[attr-defined]
    return sealed
