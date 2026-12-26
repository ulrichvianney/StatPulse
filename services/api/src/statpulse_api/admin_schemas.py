"""Schémas du back-office (`/v1/admin`). Dates en UTC (règle 8)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Role = Literal["viewer", "operator", "admin"]
REASON = Field(
    min_length=10, max_length=1000, description="Motif obligatoire (10 caractères minimum)."
)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)
    code: str = Field(min_length=6, max_length=8, description="Code TOTP à 6 chiffres.")


class AdminMe(BaseModel):
    id: uuid.UUID
    email: str
    role: Role
    csrf_token: str = Field(description="À renvoyer dans l'en-tête X-CSRF-Token des modifications.")
    expires_at: datetime
    idle_minutes: int


class ServiceState(BaseModel):
    name: str
    ok: bool
    detail: str | None = None


class QuotaState(BaseModel):
    provider: str
    remaining: int
    daily_limit: int
    reserve: int
    blocked: bool = Field(description="Sous la réserve : le fournisseur n'est plus appelé.")


class JobState(BaseModel):
    job_name: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    error: str | None
    failures_24h: int


class Health(BaseModel):
    mode: Literal["normal", "demo"]
    now: datetime = Field(description="Heure de l'application (simulée en démo).")
    services: list[ServiceState]
    switches: dict[str, bool] = Field(
        description="Tâches planifiées, réentraînement, notifications."
    )
    quota: QuotaState | None
    jobs: list[JobState]
    paused: list[JobState] = Field(description="Tâches dont la dernière exécution est en pause.")


class CoverageRow(BaseModel):
    competition: int
    name: str
    season: int
    fixtures: int
    with_result: int
    with_absences: int
    with_player_stats: int
    duplicates: int
    unmatched: int
    ok: bool


class Unmatched(BaseModel):
    id: int
    provider: str
    entity_type: str
    key: str
    external_id: str | None
    name: str | None
    context: dict[str, Any] | None
    occurrences: int
    first_seen_at: datetime
    last_seen_at: datetime


class AdoptRequest(BaseModel):
    key: str | None = Field(default=None, max_length=200, description="Clé interne « PAYS:Nom ».")


class MapRequest(BaseModel):
    team_key: str = Field(min_length=3, max_length=200)


class TeamOut(BaseModel):
    id: int
    internal_key: str
    name: str


class LedgerRow(BaseModel):
    seq: int
    entry_type: str
    prediction_id: int | None
    fixture_id: int | None
    references_seq: int | None
    reason: str | None
    created_at: datetime
    hash: str
    corrected_by: int | None = Field(
        description="Ligne d'annulation ou de remplacement, s'il y en a."
    )


class ReasonRequest(BaseModel):
    reason: str = REASON


class LedgerAction(BaseModel):
    seq: int
    hash: str
    entry_type: str


class SealedDay(BaseModel):
    day: date
    last_seq: int
    last_hash: str
    published_url: str | None
    published_at: datetime | None


class ModelOut(BaseModel):
    id: int
    model_version: str
    config_hash: str
    code_hash: str
    config: dict[str, Any]
    training_period: dict[str, Any]
    backtest_metrics: dict[str, Any] | None
    created_at: datetime


class Flag(BaseModel):
    key: str
    country: str
    platform: str
    enabled: bool
    updated_at: datetime


class FlagUpdate(BaseModel):
    key: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9_]+$")
    country: str = Field(default="*", pattern=r"^(\*|[A-Z]{2})$")
    platform: Literal["*", "ios", "android", "web"] = "*"
    enabled: bool
    reason: str = REASON
    confirm: str | None = Field(
        default=None,
        description="Activer `value_bets_enabled` exige d'y recopier la clé du drapeau.",
    )


class UserOut(BaseModel):
    id: uuid.UUID
    email: str | None
    country: str
    locale: str
    created_at: datetime
    sign_in: list[str] = Field(description="Moyens de connexion : password, apple, google.")
    vip: bool
    vip_expires_at: datetime | None


class UserDelete(BaseModel):
    reason: str = REASON
    confirm_id: uuid.UUID = Field(description="Recopie de l'identifiant du compte supprimé.")


class DeletionOut(BaseModel):
    id: int
    source: Literal["self", "admin"]
    deleted_at: datetime


class AuditOut(BaseModel):
    id: int
    at: datetime
    admin_email: str | None
    role: str | None
    action: str
    target_type: str | None
    target_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    reason: str | None
    ip: str | None
