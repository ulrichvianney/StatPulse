"""Registre des modèles, pronostics et journal immuable (règle 3 de CLAUDE.md).

`predictions`, `prediction_ledger`, `ledger_daily_hashes` et `feature_snapshots` sont en ajout
seul : un trigger PostgreSQL refuse UPDATE, DELETE et TRUNCATE. Chaque ligne du journal porte
le hash de la précédente ; une correction est une nouvelle ligne `cancel` ou `supersede`.
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from statpulse_core.models.base import Base, utcnow

GENESIS_HASH = "0" * 64


def _created() -> Any:
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


def _mode() -> Any:
    """`normal` dans le schéma public, `demo` dans le schéma démo (valeur par défaut du schéma).

    Jamais renseigné par l'application : c'est la base qui le fixe selon la chaîne écrite.
    """
    return mapped_column(String(8), nullable=False, server_default="normal")


class ModelVersion(Base):
    """Une version du moteur : configuration + empreinte du code + métriques de backtest."""

    __tablename__ = "model_versions"
    __table_args__ = (UniqueConstraint("config_hash", "code_hash", name="uq_model_version_hashes"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)  # ex. « C-1 »
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)  # code du moteur
    training_period: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    backtest_metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = _created()


class Prediction(Base):
    """Un pronostic publié (contenu complet en JSONB). Ajout seul."""

    __tablename__ = "predictions"
    __table_args__ = (
        UniqueConstraint("fixture_id", "model_version_id", "as_of", name="uq_prediction_run"),
        CheckConstraint("status IN ('provisional', 'final')", name="ck_predictions_status"),
        Index("ix_predictions_fixture", "fixture_id"),
        CheckConstraint("mode = 'normal'", name="ck_predictions_mode"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"), nullable=False)
    feature_snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("feature_snapshots.id"), nullable=False
    )
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    p_home: Mapped[float] = mapped_column(Float, nullable=False)
    p_draw: Mapped[float] = mapped_column(Float, nullable=False)
    p_away: Mapped[float] = mapped_column(Float, nullable=False)
    output: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    output_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = _created()
    mode: Mapped[str] = _mode()


class LedgerEntry(Base):
    """Ligne du journal. `hash = sha256(JSON canonique de la ligne + prev_hash)`."""

    __tablename__ = "prediction_ledger"
    __table_args__ = (
        CheckConstraint(
            "entry_type IN ('publish', 'cancel', 'supersede')", name="ck_ledger_entry_type"
        ),
        CheckConstraint(
            "(entry_type = 'publish' AND prediction_id IS NOT NULL AND references_seq IS NULL)"
            " OR (entry_type = 'cancel' AND prediction_id IS NULL AND references_seq IS NOT NULL"
            " AND reason IS NOT NULL)"
            " OR (entry_type = 'supersede' AND prediction_id IS NOT NULL"
            " AND references_seq IS NOT NULL AND reason IS NOT NULL)",
            name="ck_ledger_shape",
        ),
        CheckConstraint("references_seq IS NULL OR references_seq < seq", name="ck_ledger_ref"),
        CheckConstraint("mode = 'normal'", name="ck_prediction_ledger_mode"),
        Index("ix_ledger_prediction", "prediction_id"),
        Index(
            "uq_ledger_reference",
            "references_seq",
            unique=True,
            postgresql_where=text("references_seq IS NOT NULL"),
        ),
    )

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    entry_type: Mapped[str] = mapped_column(String(16), nullable=False)
    prediction_id: Mapped[int | None] = mapped_column(ForeignKey("predictions.id"), nullable=True)
    references_seq: Mapped[int | None] = mapped_column(
        ForeignKey("prediction_ledger.seq"), nullable=True
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    mode: Mapped[str] = _mode()


class LedgerDailyHash(Base):
    """Hash de la dernière ligne du journal de chaque jour UTC écoulé. Ajout seul."""

    __tablename__ = "ledger_daily_hashes"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    last_seq: Mapped[int] = mapped_column(ForeignKey("prediction_ledger.seq"), nullable=False)
    last_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = _created()


class LedgerPublication(Base):
    """Publication externe du hash d'un jour scellé (dépôt public `statpulse-ledger`).

    Chaîne de production seulement (schéma `public`) : la démo ne publie jamais. Une ligne
    par jour, écrite une fois la publication confirmée par le dépôt distant.
    """

    __tablename__ = "ledger_publications"

    day: Mapped[date] = mapped_column(ForeignKey("ledger_daily_hashes.day"), primary_key=True)
    last_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    path: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    published_at: Mapped[datetime] = _created()


class PredictionSettlement(Base):
    """Règlement d'un pronostic publié : résultat à 90 min et scores de probabilité. Ajout seul.

    `replay` : ligne publiée en rejeu (jamais comptée dans le track record).
    """

    __tablename__ = "prediction_settlements"
    __table_args__ = (
        UniqueConstraint("ledger_seq", name="uq_settlement_ledger_seq"),
        CheckConstraint("outcome IN ('H', 'D', 'A')", name="ck_settlement_outcome"),
        CheckConstraint("mode = 'normal'", name="ck_prediction_settlements_mode"),
        Index("ix_settlements_fixture", "fixture_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    prediction_id: Mapped[int] = mapped_column(ForeignKey("predictions.id"), nullable=False)
    ledger_seq: Mapped[int] = mapped_column(ForeignKey("prediction_ledger.seq"), nullable=False)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False)
    competition_id: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(1), nullable=False)
    p_home: Mapped[float] = mapped_column(Float, nullable=False)
    p_draw: Mapped[float] = mapped_column(Float, nullable=False)
    p_away: Mapped[float] = mapped_column(Float, nullable=False)
    log_loss: Mapped[float] = mapped_column(Float, nullable=False)
    brier: Mapped[float] = mapped_column(Float, nullable=False)
    favourite_won: Mapped[bool] = mapped_column(Boolean, nullable=False)
    replay: Mapped[bool] = mapped_column(Boolean, nullable=False)
    settled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    mode: Mapped[str] = _mode()


class DemoClockState(Base):
    """Horloge du mode démo (une seule ligne) : voir statpulse_core.clock."""

    __tablename__ = "demo_clock"
    __table_args__ = (CheckConstraint("id = 1", name="ck_demo_clock_single_row"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    sim_anchor: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    real_anchor: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    speed: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    processed_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime] = _created()
