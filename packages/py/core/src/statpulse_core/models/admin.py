"""Back-office : comptes administrateurs (séparés des comptes utilisateurs), sessions courtes,
journal d'audit en ajout seul, et trace minimale des suppressions de compte.

Heure réelle partout ici (sécurité) : l'horloge simulée du mode démo ne doit ni prolonger ni
écourter une session, ni antidater une ligne d'audit (docs/adr/0013-back-office.md).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from statpulse_core.models.base import Base, utcnow

ADMIN_ROLES = ("viewer", "operator", "admin")


def _created() -> Any:
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class AdminUser(Base):
    """Compte du back-office. Créé par la CLI uniquement ; TOTP obligatoire dès la création."""

    __tablename__ = "admin_users"
    __table_args__ = (
        CheckConstraint("role IN ('viewer', 'operator', 'admin')", name="ck_admin_role"),
        CheckConstraint("email = lower(email)", name="ck_admin_email_lower"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    # secret TOTP chiffré (AES-GCM, clé dérivée de ADMIN_SECRET_KEY) : nonce + texte chiffré
    totp_secret: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    # dernier pas TOTP accepté : un code déjà utilisé est refusé (rejeu)
    totp_last_step: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    disabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failed_logins: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created()


class AdminSession(Base):
    """Session du back-office : seul le hash du jeton est stocké. Expire après une courte
    inactivité et, quoi qu'il arrive, après une durée maximale."""

    __tablename__ = "admin_sessions"
    __table_args__ = (Index("ix_admin_sessions_admin", "admin_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    admin_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin_users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = _created()
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AuditLog(Base):
    """Journal d'audit du back-office. Ajout seul (trigger PostgreSQL) : qui, quand, quoi,
    avant/après, motif. Les connexions (réussies ou non) y figurent aussi."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_at", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _created()
    admin_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    admin_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AccountDeletion(Base):
    """Trace d'une suppression de compte, sans donnée personnelle : empreinte de l'identifiant,
    date, origine (l'utilisateur dans l'app, sur le site après confirmation par e-mail, ou un
    administrateur sur demande). Ajout seul."""

    __tablename__ = "account_deletions"
    __table_args__ = (
        CheckConstraint("source IN ('self', 'web', 'admin')", name="ck_account_deletion_source"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    deleted_at: Mapped[datetime] = _created()
