"""Horloge unique de l'application (mode normal ou démonstration).

Tout le code qui décide « quelle heure est-il pour l'application » (moteur, journal, API,
worker) appelle `now()` au lieu de `datetime.now()`.

- Mode normal (`STATPULSE_MODE=normal`, défaut) : l'heure réelle, en UTC.
- Mode démo (`STATPULSE_MODE=demo`) : une heure simulée, qui part d'une date passée et avance à
  `speed` fois le temps réel (0 = seulement par avance manuelle, `statpulse demo advance`).
  L'état de l'horloge démo est en base (`demo_clock`) pour que CLI, API et worker voient la
  même heure ; `load_clock()` le recharge.

Exception volontaire : l'ingestion, le quota et le cache des fournisseurs gardent l'heure
réelle (`real_now()`). Ce sont des faits du monde réel : une absence est vue *aujourd'hui*, le
quota du fournisseur se compte en jours réels.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

Mode = Literal["normal", "demo"]


def real_now() -> datetime:
    """Heure réelle UTC (ingestion, quota, cache fournisseur)."""
    return datetime.now(UTC)


class Clock(Protocol):
    @property
    def mode(self) -> Mode: ...

    def now(self) -> datetime: ...


@dataclass(frozen=True)
class SystemClock:
    mode: Mode = "normal"

    def now(self) -> datetime:
        return real_now()


@dataclass(frozen=True)
class DemoClock:
    """Heure simulée : `sim_anchor` à l'instant réel `real_anchor`, puis `speed` x temps réel."""

    sim_anchor: datetime
    real_anchor: datetime
    speed: float = 0.0
    mode: Mode = "demo"

    def now(self) -> datetime:
        elapsed = (real_now() - self.real_anchor).total_seconds() * self.speed
        return (self.sim_anchor + timedelta(seconds=max(elapsed, 0.0))).astimezone(UTC)


_current: Clock = SystemClock()


def get_clock() -> Clock:
    return _current


def set_clock(clock: Clock) -> None:
    global _current
    _current = clock


def now() -> datetime:
    """Heure de l'application (simulée en mode démo)."""
    return _current.now()
