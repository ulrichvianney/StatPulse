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

Répétition locale seulement (`STATPULSE_REHEARSAL_CLOCK`, refusée sans
`STATPULSE_REHEARSAL=true`) : `PilotedClock` donne une heure de production pilotée. Dans le
worker et la CLI (sauf les comptes du back-office), elle décale aussi `real_now()`
(`shift_real_time`), comme `faketime` : tout le processus vit à la même heure que le simulateur
d'API-Sports (fenêtres J-1 et H-45, ingestion, quota, cache, horodatages par défaut des
modèles, surveillance). L'API, elle, ne décale que l'heure de l'application : comptes, jetons et
liens d'e-mail restent à l'heure réelle (PyJWT juge `iat` et `exp` sur l'horloge du système).
`wall_now()` donne toujours l'heure du système.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

Mode = Literal["normal", "demo"]


def wall_now() -> datetime:
    """Heure du système, jamais décalée (garde-fous qui ne doivent pas suivre l'horloge
    pilotée de la répétition)."""
    return datetime.now(UTC)


def real_now() -> datetime:
    """Heure réelle UTC (ingestion, quota, cache fournisseur) ; décalée seulement par l'horloge
    pilotée de la répétition locale (`shift_real_time`)."""
    shift = _real_shift
    return shift.now() if shift is not None else wall_now()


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


@dataclass(frozen=True)
class PilotedClock:
    """Heure de production pilotée, pour la répétition locale seulement
    (`STATPULSE_REHEARSAL_CLOCK`, refusée sans `STATPULSE_REHEARSAL=true`) : `sim_anchor` à
    l'instant réel `real_anchor`, puis `speed` x temps réel. Chaîne normale (production), à la
    différence de `DemoClock`."""

    sim_anchor: datetime
    real_anchor: datetime
    speed: float = 1.0
    mode: Mode = "normal"

    def now(self) -> datetime:
        elapsed = (wall_now() - self.real_anchor).total_seconds() * self.speed
        return (self.sim_anchor + timedelta(seconds=max(elapsed, 0.0))).astimezone(UTC)


MAX_PILOTED_SPEED = 60.0  # Beat relit l'heure chaque seconde : au-delà, des */5 min se fondent


def parse_piloted(text: str) -> PilotedClock:
    """`HEURE_SIMULÉE,INSTANT_RÉEL[,VITESSE]` en ISO 8601 avec fuseau, ex.
    `2027-01-09T17:00:00Z,2026-12-29T21:30:00Z,60` (vitesse 1 par défaut, de 1 à 60). L'heure
    simulée n'est jamais antérieure à l'instant réel : les données déjà ingérées restent
    antérieures à tout pronostic (point-in-time)."""
    parts = [p.strip() for p in text.split(",")]
    if len(parts) not in (2, 3):
        raise ValueError("attendu : HEURE_SIMULÉE,INSTANT_RÉEL[,VITESSE]")
    sim, real = (datetime.fromisoformat(p) for p in parts[:2])
    if sim.tzinfo is None or real.tzinfo is None:
        raise ValueError("heures avec fuseau attendues (ex. 2027-01-09T17:00:00Z)")
    speed = float(parts[2]) if len(parts) == 3 else 1.0
    # au moins 1 : l'heure pilotée ne repasse jamais derrière l'heure du système, que gardent
    # l'API et PostgreSQL (`now()`)
    if not 1.0 <= speed <= MAX_PILOTED_SPEED:
        raise ValueError(f"vitesse entre 1 et {MAX_PILOTED_SPEED:g}")
    if sim < real:
        raise ValueError("heure simulée antérieure à l'instant réel d'ancrage")
    return PilotedClock(sim.astimezone(UTC), real.astimezone(UTC), speed)


_current: Clock = SystemClock()
_real_shift: PilotedClock | None = None


def shift_real_time(piloted: PilotedClock | None) -> None:
    """Décale `real_now()` sur l'heure pilotée (worker et CLI de la répétition), ou l'annule."""
    global _real_shift
    _real_shift = piloted


def get_clock() -> Clock:
    return _current


def set_clock(clock: Clock) -> None:
    global _current
    _current = clock


def now() -> datetime:
    """Heure de l'application (simulée en mode démo)."""
    return _current.now()
