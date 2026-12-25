"""Base déclarative et utilitaires communs. Toutes les dates sont en UTC (règle 8)."""

from datetime import UTC, datetime

from sqlalchemy.orm import DeclarativeBase

# Valeur du scope « tous pays / toutes plateformes » dans feature_flags.
ANY = "*"


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass
