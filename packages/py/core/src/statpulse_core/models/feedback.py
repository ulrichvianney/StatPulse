"""Retours envoyés depuis l'app (Compte → Donner un avis), lus dans le back-office.

Table du schéma `public`, commune aux modes normal et démo comme les comptes, et supprimée avec
le compte (ON DELETE CASCADE). La capture d'écran est facultative : elle n'est acceptée qu'avec
l'accord explicite de l'utilisateur, daté dans `screenshot_consent_at`, et l'API la réencode en
JPEG sans métadonnées (EXIF, position) avant de l'enregistrer.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    LargeBinary,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from statpulse_core.models.base import Base, utcnow

FEEDBACK_MAX_MESSAGE = 4000


class Feedback(Base):
    """Un retour : message, version de l'app, plateforme et capture facultative."""

    __tablename__ = "feedback"
    __table_args__ = (
        CheckConstraint("platform IN ('ios', 'android')", name="ck_feedback_platform"),
        CheckConstraint(
            f"char_length(message) BETWEEN 1 AND {FEEDBACK_MAX_MESSAGE}",
            name="ck_feedback_message",
        ),
        # pas de capture sans accord daté, pas d'accord daté sans capture
        CheckConstraint(
            "(screenshot IS NULL) = (screenshot_consent_at IS NULL)", name="ck_feedback_consent"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    app_version: Mapped[str] = mapped_column(String(32), nullable=False)
    platform: Mapped[str] = mapped_column(String(8), nullable=False)
    # JPEG réencodé ; jamais chargé avec la ligne (liste du back-office), lu à part
    screenshot: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    screenshot_consent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        server_default=func.now(),
        index=True,
    )
