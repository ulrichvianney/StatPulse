"""Comptes, connexions, jetons de rafraîchissement, droits VIP et événements RevenueCat.

Règle 4 de CLAUDE.md : les droits (`entitlements`) ne sont écrits que par les webhooks
RevenueCat ; l'app n'est jamais une source de vérité. Les données personnelles (e-mail,
identités Apple/Google, jetons, droits) sont effacées à la suppression du compte ; le journal
des événements RevenueCat garde l'identifiant d'événement (idempotence) mais perd son contenu.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from statpulse_core.models.base import Base, utcnow


def _ts(nullable: bool = False) -> Any:
    return mapped_column(DateTime(timezone=True), nullable=nullable)


def _created() -> Any:
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class User(Base):
    """Compte. `email` est en minuscules ; absent pour un compte Apple/Google seul."""

    __tablename__ = "users"
    __table_args__ = (
        Index("uq_users_email", "email", unique=True, postgresql_where="email IS NOT NULL"),
        CheckConstraint("country ~ '^[A-Z]{2}$'", name="ck_users_country"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    country: Mapped[str] = mapped_column(String(2), nullable=False)
    locale: Mapped[str] = mapped_column(String(8), nullable=False, server_default="fr")
    # âge déclaratif : on garde seulement l'instant où « 18 ans et plus » a été déclaré
    adult_confirmed_at: Mapped[datetime] = _ts()
    created_at: Mapped[datetime] = _created()


class AuthIdentity(Base):
    """Connexion Apple ou Google : (fournisseur, `sub` du jeton d'identité) -> compte."""

    __tablename__ = "auth_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="uq_auth_identities_provider_subject"),
        CheckConstraint("provider IN ('apple', 'google')", name="ck_auth_identities_provider"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    # empreinte HMAC (EMAIL_HASH_KEY) de l'adresse vérifiée fournie par Apple/Google, jamais
    # l'adresse : retrouve le compte quand la personne tape son adresse (suppression sur le web)
    email_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Apple seulement : jeton de rafraîchissement obtenu en échange du code d'autorisation, et
    # identifiant de l'app (variante) qui l'a obtenu ; sert uniquement à révoquer l'autorisation
    # à la suppression du compte. Inutilisable sans la clé Sign in with Apple du serveur.
    apple_refresh_token: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    apple_client_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = _created()


class EmailToken(Base):
    """Lien envoyé par e-mail (suppression du compte, nouveau mot de passe) : usage unique,
    courte durée, seul le hash du jeton est stocké. Effacé avec le compte."""

    __tablename__ = "email_tokens"
    __table_args__ = (
        CheckConstraint("purpose IN ('delete', 'reset')", name="ck_email_tokens_purpose"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    purpose: Mapped[str] = mapped_column(String(8), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = _ts()
    used_at: Mapped[datetime | None] = _ts(nullable=True)


class RefreshToken(Base):
    """Jeton de rafraîchissement (haché) ; rotation à chaque usage, famille révocable."""

    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    family: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    expires_at: Mapped[datetime] = _ts()
    revoked_at: Mapped[datetime | None] = _ts(nullable=True)
    created_at: Mapped[datetime] = _created()


class Entitlement(Base):
    """Droit d'un compte (ex. `vip`), écrit uniquement depuis les webhooks RevenueCat.

    `expires_at` nul = sans expiration (achat à vie). `last_event_at` ordonne les événements :
    un événement plus ancien que le dernier appliqué ne change rien (livraison désordonnée).
    """

    __tablename__ = "entitlements"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    entitlement: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime | None] = _ts(nullable=True)
    product_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_event_id: Mapped[str] = mapped_column(String(100), nullable=False)
    last_event_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _created()


class RevenueCatEvent(Base):
    """Journal des webhooks reçus ; la clé `event_id` rend leur traitement idempotent."""

    __tablename__ = "revenuecat_events"
    __table_args__ = (
        CheckConstraint(
            "status IN ('applied', 'ignored', 'stale')", name="ck_revenuecat_events_status"
        ),
    )

    event_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    app_user_id: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    event_at: Mapped[datetime | None] = _ts(nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    received_at: Mapped[datetime] = _created()
