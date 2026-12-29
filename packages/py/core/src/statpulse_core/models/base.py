"""Base déclarative et utilitaires communs. Toutes les dates sont en UTC (règle 8)."""

from datetime import datetime

from sqlalchemy.orm import DeclarativeBase

from statpulse_core import clock

# Valeur du scope « tous pays / toutes plateformes » dans feature_flags.
ANY = "*"


def utcnow() -> datetime:
    """Horodatage par défaut : heure réelle (décalée par l'horloge pilotée de la répétition
    dans le worker et la CLI, comme le reste du processus)."""
    return clock.real_now()


class Base(DeclarativeBase):
    pass
