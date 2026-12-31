"""Exploitation : drapeaux, traces de tâches, cache brut, quota, entités non rapprochées, rôle de
la base sur le serveur."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from statpulse_core.models.base import ANY, Base, utcnow


class FeatureFlag(Base):
    """Drapeau de fonctionnalité, par pays et par plateforme (`*` = tous)."""

    __tablename__ = "feature_flags"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    country: Mapped[str] = mapped_column(String(8), primary_key=True, default=ANY)
    platform: Mapped[str] = mapped_column(String(16), primary_key=True, default=ANY)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class JobRun(Base):
    """Trace d'exécution d'une tâche planifiée ou ponctuelle."""

    __tablename__ = "job_runs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    job_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class RawPayload(Base):
    """Réponse brute d'un fournisseur (cache). Ajout seul : jamais modifiée.

    Une réponse en erreur n'est jamais écrite ici (règle 5). `params_hash` identifie
    de façon unique (fournisseur, endpoint, paramètres normalisés).
    """

    __tablename__ = "raw_payloads"
    __table_args__ = (UniqueConstraint("params_hash", name="uq_raw_payloads_params_hash"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(100), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    params_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    body: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[int] = mapped_column(Integer, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


Index("ix_raw_payloads_provider_endpoint", RawPayload.provider, RawPayload.endpoint)


class ProviderQuota(Base):
    """Appels comptés par fournisseur et par jour UTC (garde-fou de quota, règle 5)."""

    __tablename__ = "provider_quota"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    calls_counted: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    daily_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_remaining: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class UnmatchedEntity(Base):
    """File des entités fournisseur sans correspondance interne (jamais créées en silence)."""

    __tablename__ = "unmatched_entities"
    __table_args__ = (
        UniqueConstraint("provider", "entity_type", "key", name="uq_unmatched_entities_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # Identifiant fournisseur s'il existe, sinon le nom.
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    context: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    occurrences: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    resolved: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )


class ServerRole(Base):
    """Rôle de la base sur le serveur (une seule ligne, jamais modifiée ni supprimée) :
    `production` ou `demo`, écrit au premier déploiement (`statpulse server claim`) et vérifié
    au démarrage de l'API et du worker (docs/adr/0020)."""

    __tablename__ = "server_role"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_server_role_single_row"),
        CheckConstraint("role IN ('production', 'demo')", name="ck_server_role_role"),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    claimed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
