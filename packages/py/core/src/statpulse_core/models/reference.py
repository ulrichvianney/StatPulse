"""Référentiel : compétitions, saisons, équipes, joueurs et leurs alias fournisseur."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from statpulse_core.models.base import Base, utcnow


class Competition(Base):
    """Compétition. L'identifiant API-Sports (39, 140, 135, 78, 61, 2, 3) est une donnée."""

    __tablename__ = "competitions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    api_sports_id: Mapped[int] = mapped_column(nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # league | cup


class Season(Base):
    """Saison d'une compétition ; `year` est l'année de début (2024 pour 2024-25).

    `coverage` : ce que le fournisseur dit couvrir pour la saison (`/leagues`, ex.
    `fixtures.statistics_fixtures`, `injuries`, `players`) ; le backfill saute ce qui n'est pas
    couvert et `data-report` le signale au lieu de compter un manque.
    """

    __tablename__ = "seasons"
    __table_args__ = (
        UniqueConstraint("competition_id", "year", name="uq_seasons_competition_year"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"), nullable=False)
    year: Mapped[int] = mapped_column(nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_current: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    coverage: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class Team(Base):
    """Équipe (nom interne canonique). `internal_key` est de la forme `ENG:Man City`."""

    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    internal_key: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class TeamAlias(Base):
    """Correspondance (fournisseur, identifiant ou nom externe) -> équipe interne."""

    __tablename__ = "team_aliases"
    __table_args__ = (
        CheckConstraint("external_id IS NOT NULL OR name IS NOT NULL", name="ck_team_aliases_ref"),
        Index(
            "uq_team_aliases_provider_external_id",
            "provider",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
        Index(
            "uq_team_aliases_provider_name",
            "provider",
            "name",
            unique=True,
            postgresql_where=text("name IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)


class TeamLogo(Base):
    """Logo d'une équipe (PNG contrôlé), servi par notre API : l'app n'appelle jamais le
    fournisseur. `sha256` sert d'ETag et de version dans l'URL ; une erreur n'est jamais stockée.
    """

    __tablename__ = "team_logos"

    team_id: Mapped[int] = mapped_column(
        ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(64), nullable=False)
    content_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # jamais chargé avec la ligne (liste des équipes) : lu à part quand on sert l'image
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Player(Base):
    __tablename__ = "players"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    firstname: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lastname: Mapped[str | None] = mapped_column(String(100), nullable=True)
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    nationality: Mapped[str | None] = mapped_column(String(64), nullable=True)
    position: Mapped[str | None] = mapped_column(String(32), nullable=True)


class PlayerAlias(Base):
    """Correspondance (fournisseur, identifiant ou nom externe) -> joueur interne."""

    __tablename__ = "player_aliases"
    __table_args__ = (
        CheckConstraint(
            "external_id IS NOT NULL OR name IS NOT NULL", name="ck_player_aliases_ref"
        ),
        Index(
            "uq_player_aliases_provider_external_id",
            "provider",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
