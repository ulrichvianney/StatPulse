"""Matchs : fixtures, résultats, absences, compositions et statistiques de joueurs."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from statpulse_core.models.base import Base, utcnow


def _now() -> Any:
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class Fixture(Base):
    """Match. `kickoff_at` est en UTC. Clé d'idempotence : `api_sports_id`."""

    __tablename__ = "fixtures"
    __table_args__ = (
        Index("ix_fixtures_season_kickoff", "season_id", "kickoff_at"),
        Index("ix_fixtures_kickoff", "kickoff_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    api_sports_id: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"), nullable=False)
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id"), nullable=False)
    round: Mapped[str | None] = mapped_column(String(100), nullable=True)
    kickoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False)  # FT, AET, PEN, NS, PST...
    home_team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    away_team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    is_neutral: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    updated_at: Mapped[datetime] = _now()


class FixtureResult(Base):
    """Scores d'un match, stockés séparément : 90 min, prolongation, tirs au but."""

    __tablename__ = "fixture_results"

    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), primary_key=True)
    ft_home: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # score.fulltime
    ft_away: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    et_home: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # score.extratime
    et_away: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    pen_home: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # score.penalty
    pen_away: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    updated_at: Mapped[datetime] = _now()


class Absence(Base):
    """Joueur absent ou incertain pour un match.

    `first_seen_at` : première fois que nous l'avons vu (jamais modifié, sert au point-in-time).
    `fetched_at` : dernière ingestion. `availability` : `observed` si vu avant le coup d'envoi,
    `estimated` si vu après (backfill) ; on suppose alors qu'il était connu à
    `available_at_estimated` (coup d'envoi - 2 h), pour les rejeux seulement.
    """

    __tablename__ = "absences"
    __table_args__ = (
        UniqueConstraint("fixture_id", "player_id", name="uq_absences_fixture_player"),
        CheckConstraint(
            "(availability = 'observed' AND available_at_estimated IS NULL)"
            " OR (availability = 'estimated' AND available_at_estimated IS NOT NULL)",
            name="ck_absences_availability",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False, index=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)  # Missing Fixture | Questionable
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    fetched_at: Mapped[datetime] = _now()
    first_seen_at: Mapped[datetime] = _now()
    availability: Mapped[str] = mapped_column(
        String(16), nullable=False, default="observed", server_default="observed"
    )
    available_at_estimated: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # `type` est le dernier type vu (depuis `type_since`) ; `first_type` celui de la 1re
    # observation. Le moteur lit le type valable à as_of : aucune fuite d'un changement tardif.
    first_type: Mapped[str] = mapped_column(String(32), nullable=False)
    type_since: Mapped[datetime] = _now()


class Lineup(Base):
    """Composition (plan Pro) : une ligne par joueur et par équipe pour un match."""

    __tablename__ = "lineups"
    __table_args__ = (
        UniqueConstraint(
            "fixture_id", "team_id", "player_id", name="uq_lineups_fixture_team_player"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False, index=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False)
    is_starter: Mapped[bool] = mapped_column(nullable=False)
    position: Mapped[str | None] = mapped_column(String(8), nullable=True)
    shirt_number: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    formation: Mapped[str | None] = mapped_column(String(16), nullable=True)
    fetched_at: Mapped[datetime] = _now()


class FixtureDetail(Base):
    """Détail d'un match lu chez le fournisseur (plan Pro, `/fixtures?ids=`) et ce qu'il contenait.

    `fixture_status` est le statut du match à la dernière lecture : un détail lu avant la fin
    (compositions) est relu une fois le match terminé ; un match terminé déjà lu ne l'est plus.
    Les `has_*` ne repassent jamais à faux : une relecture vide n'efface pas ce qui est en base.
    `missing_reads` compte les lectures manquées d'affilée : match terminé absent de la réponse
    (réponse tronquée ?), terminé en base mais pas chez le fournisseur (statut corrigé après
    coup), ou terminé sans tirs cadrés alors que la saison les couvre (publiés en retard). Il
    est redemandé une fois au passage suivant, puis plus jamais.
    """

    __tablename__ = "fixture_details"

    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), primary_key=True)
    fixture_status: Mapped[str] = mapped_column(String(8), nullable=False)
    has_statistics: Mapped[bool] = mapped_column(nullable=False)
    has_lineups: Mapped[bool] = mapped_column(nullable=False)
    has_players: Mapped[bool] = mapped_column(nullable=False)
    missing_reads: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    first_fetched_at: Mapped[datetime] = _now()
    fetched_at: Mapped[datetime] = _now()


class PlayerMatchStat(Base):
    """Statistiques d'un joueur sur un match (plan Pro)."""

    __tablename__ = "player_match_stats"
    __table_args__ = (
        UniqueConstraint("fixture_id", "team_id", "player_id", name="uq_pms_fixture_team_player"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False, index=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False)
    minutes: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    rating: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    goals: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    assists: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    stats: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    fetched_at: Mapped[datetime] = _now()


class PlayerSeasonStat(Base):
    """Statistiques d'un joueur sur une saison, pour une équipe."""

    __tablename__ = "player_season_stats"
    __table_args__ = (
        UniqueConstraint("player_id", "team_id", "season_id", name="uq_pss_player_team_season"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), nullable=False)
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id"), nullable=False, index=True)
    appearances: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    minutes: Mapped[int | None] = mapped_column(nullable=True)
    rating: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    goals: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    assists: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    position: Mapped[str | None] = mapped_column(String(32), nullable=True)
    stats: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    fetched_at: Mapped[datetime] = _now()
