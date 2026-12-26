"""Appareils, préférences de notification, matchs suivis, jeu responsable, notifications envoyées.

Tables du schéma `public` (communes aux modes normal et démo, comme les comptes). Le serveur
applique seul les réglages de jeu responsable (plafond quotidien, pause) : l'app ne fait que
les afficher et les modifier par l'API. Tout est supprimé avec le compte (ON DELETE CASCADE).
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
    SmallInteger,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from statpulse_core.models.base import Base, utcnow

DEFAULT_DAILY_CAP = 3
MAX_DAILY_CAP = 10


def _created() -> Any:
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


def _user_fk(primary_key: bool = False) -> Any:
    return mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=primary_key,
        nullable=False,
        index=not primary_key,
    )


class Device(Base):
    """Appareil qui reçoit les notifications (jeton Expo Push), avec sa langue et son fuseau."""

    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint("platform IN ('ios', 'android')", name="ck_devices_platform"),
        CheckConstraint("locale IN ('fr', 'en')", name="ck_devices_locale"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = _user_fk()
    expo_token: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    platform: Mapped[str] = mapped_column(String(8), nullable=False)
    locale: Mapped[str] = mapped_column(String(8), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)  # IANA (Europe/Paris)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class NotificationPreference(Base):
    """Préférences ; sans ligne : alertes des matchs suivis oui, nouveaux pronostics non."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[uuid.UUID] = _user_fk(primary_key=True)
    followed_updates: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    new_predictions: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = _created()


class FollowedFixture(Base):
    """Match suivi : ses recalculs H-45 déclenchent une alerte (si les préférences le veulent)."""

    __tablename__ = "followed_fixtures"

    user_id: Mapped[uuid.UUID] = _user_fk(primary_key=True)
    fixture_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("fixtures.id"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = _created()


class ResponsibleGaming(Base):
    """Plafond de notifications par 24 h glissantes et pause jusqu'à une date (ADR 0011)."""

    __tablename__ = "responsible_gaming"
    __table_args__ = (
        CheckConstraint(
            f"daily_notification_cap BETWEEN 0 AND {MAX_DAILY_CAP}", name="ck_rg_daily_cap"
        ),
    )

    user_id: Mapped[uuid.UUID] = _user_fk(primary_key=True)
    daily_notification_cap: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=DEFAULT_DAILY_CAP
    )
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = _created()


class Notification(Base):
    """Notification préparée puis envoyée, sautée ou expirée ; unique par (compte, mode, clé).

    `created_at`, `sent_at` et `expires_at` suivent l'horloge du mode (simulée en démo) ;
    `sent_real_at` est l'heure réelle de l'envoi (plafond).
    """

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "mode", "dedupe_key", name="uq_notifications_dedupe"),
        CheckConstraint("mode IN ('normal', 'demo')", name="ck_notifications_mode"),
        CheckConstraint(
            "kind IN ('followed_update', 'new_predictions')", name="ck_notifications_kind"
        ),
        CheckConstraint(
            "status IN ('pending', 'sent', 'skipped_pause', 'skipped_cap', 'skipped_no_device',"
            " 'expired', 'failed')",
            name="ck_notifications_status",
        ),
        Index("ix_notifications_pending", "mode", "status", "expires_at"),
        Index("ix_notifications_user_sent", "user_id", "sent_real_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = _user_fk()
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(100), nullable=False)
    fixture_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # heure réelle de l'envoi : plafond compté sur les vraies 24 h, tous modes confondus
    sent_real_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(String(200), nullable=True)
