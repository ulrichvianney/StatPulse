"""Variables du moteur construites depuis PostgreSQL, point-in-time (règle 2).

`build_features(session, fixture_ids, as_of)` renvoie tout ce dont le moteur a besoin pour
pronostiquer ces matchs « comme si on était à `as_of` » :

- historique : matchs terminés dont le résultat était connu à `as_of` (coup d'envoi + délai
  de 3 h <= as_of), scores à 90 minutes, tirs cadrés quand ils existent ;
- absences : seulement les lignes vues pour la première fois avant `as_of`
  (`first_seen_at <= as_of`, jamais réécrit), c'est-à-dire ce que nous savions réellement à cet
  instant ; pondérées par l'importance des joueurs en saison N-1. En rejeu (`replay=True`,
  backtests et mode démo, jamais pour un pronostic publié en temps réel), les absences vues
  après le match (`availability = 'estimated'`) comptent comme connues à
  `available_at_estimated` (coup d'envoi - 2 h) ;
- compositions officielles : connues si des lignes `lineups` existent avant `as_of` ;
- Elo : calculé par le moteur à partir de cet historique.

Rien de postérieur à `as_of` n'est lu : les requêtes filtrent sur le temps, et le test
`test_features_point_in_time.py` vérifie que des données ajoutées après `as_of` ne changent
pas un bit des variables ni des probabilités.

La provenance des absences (`observed` / `estimated`) est écrite dans les variables figées et
dans `data_quality`.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from statpulse_core.models import (
    Absence,
    Competition,
    FeatureSnapshot,
    Fixture,
    FixtureResult,
    Lineup,
    PlayerSeasonStat,
    Season,
    Team,
    TeamMatchStat,
)
from statpulse_engine.contracts import HistoricalMatch, TeamAbsences, UpcomingFixture
from statpulse_engine.hashing import canonical_hash
from statpulse_engine.weights import (
    MISSING,
    QUESTIONABLE,
    PlayerImportance,
    SeasonStatRow,
    player_importance,
    weighted_absences,
)

FINISHED = ("FT", "AET", "PEN")
# Un résultat n'est considéré connu qu'après ce délai depuis le coup d'envoi (prolongation
# et tirs au but compris).
RESULT_DELAY = timedelta(hours=3)
SNAPSHOT_VERSION = 2


class FeatureError(Exception):
    """Entrées incohérentes (match introuvable, déjà commencé à `as_of`)."""


@dataclass(frozen=True)
class FeatureSet:
    as_of: datetime
    history: list[HistoricalMatch]
    fixtures: list[UpcomingFixture]
    history_digest: str
    snapshots: dict[int, dict[str, Any]]  # par identifiant de match : variables à figer


def season_label(year: int) -> str:
    return f"{year}-{(year + 1) % 100:02d}"


def as_utc(value: datetime) -> datetime:
    """Horodatage UTC avec fuseau (règle 8) ; un datetime naïf est supposé UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@dataclass
class _Row:
    fixture: Fixture
    result: FixtureResult | None
    year: int
    competition: str
    league: bool
    home: str
    away: str


async def _rows(session: AsyncSession, *conditions: Any) -> list[_Row]:
    home, away = aliased(Team), aliased(Team)
    stmt = (
        select(
            Fixture,
            FixtureResult,
            Season.year,
            Competition.api_sports_id,
            Competition.kind,
            home.internal_key,
            away.internal_key,
        )
        .join(Season, Season.id == Fixture.season_id)
        .join(Competition, Competition.id == Fixture.competition_id)
        .join(home, home.id == Fixture.home_team_id)
        .join(away, away.id == Fixture.away_team_id)
        .outerjoin(FixtureResult, FixtureResult.fixture_id == Fixture.id)
        .where(*conditions)
        .order_by(Fixture.kickoff_at, Fixture.id)
    )
    return [
        _Row(f, r, int(y), str(cid), kind == "league", h, a)
        for f, r, y, cid, kind, h, a in (await session.execute(stmt)).all()
    ]


async def build_features(
    session: AsyncSession, fixture_ids: Sequence[int], as_of: datetime, *, replay: bool = False
) -> FeatureSet:
    as_of = as_utc(as_of)
    targets = await _rows(session, Fixture.id.in_(list(fixture_ids)))
    missing = set(fixture_ids) - {t.fixture.id for t in targets}
    if missing:
        raise FeatureError(f"match(s) introuvable(s) : {sorted(missing)}")
    started = [t.fixture.id for t in targets if t.fixture.kickoff_at <= as_of]
    if started:
        raise FeatureError(f"match(s) déjà commencé(s) à as_of={as_of.isoformat()} : {started}")

    cutoff = as_of - RESULT_DELAY
    past = await _rows(
        session,
        Fixture.kickoff_at <= cutoff,
        Fixture.status.in_(FINISHED),
        FixtureResult.ft_home.is_not(None),
        FixtureResult.ft_away.is_not(None),
    )

    # tirs cadrés : faits connus dès la fin du match, donc sans filtre sur `fetched_at`
    shots: dict[tuple[int, int], int | None] = {}
    sot_stmt = (
        select(TeamMatchStat.fixture_id, TeamMatchStat.team_id, TeamMatchStat.shots_on_target)
        .join(Fixture, Fixture.id == TeamMatchStat.fixture_id)
        .where(Fixture.kickoff_at <= cutoff)
    )
    for fid, tid, sot in (await session.execute(sot_stmt)).all():
        shots[(fid, tid)] = sot

    # absences : uniquement ce que nous savions à `as_of`
    absent: dict[int, dict[int, list[tuple[int, str]]]] = defaultdict(lambda: defaultdict(list))
    estimated: set[int] = set()  # matchs dont au moins une absence est estimée
    known = Absence.first_seen_at <= as_of
    if replay:
        known = or_(
            known,
            and_(Absence.availability == "estimated", Absence.available_at_estimated <= as_of),
        )
    # type valable à as_of : le type courant s'il était déjà connu, sinon le premier observé
    # (les lignes estimées n'ont, par construction, qu'un type vu après le match)
    kind_at = case(
        (or_(Absence.type_since <= as_of, Absence.availability == "estimated"), Absence.type),
        else_=Absence.first_type,
    )
    abs_stmt = (
        select(
            Absence.fixture_id, Absence.team_id, Absence.player_id, kind_at, Absence.availability
        )
        .where(known)
        .order_by(Absence.fixture_id, Absence.team_id, Absence.player_id)  # sommes reproductibles
    )
    wanted = {r.fixture.id for r in past} | {t.fixture.id for t in targets}
    for fid, tid, pid, kind, provenance in (await session.execute(abs_stmt)).all():
        if fid in wanted:
            absent[fid][tid].append((pid, kind))
            if provenance == "estimated":
                estimated.add(fid)

    def availability(fixture_id: int, team_id: int) -> str | None:
        """Provenance au niveau du match : estimée dès qu'une ligne du match l'est."""
        if fixture_id not in absent:
            return None  # aucune information d'absence pour ce match
        return "estimated" if fixture_id in estimated else "observed"

    # compositions officielles connues à as_of (les deux équipes)
    lineup_stmt = (
        select(Lineup.fixture_id, Lineup.team_id)
        .where(Lineup.fixture_id.in_([t.fixture.id for t in targets]), Lineup.fetched_at <= as_of)
        .distinct()
    )
    lineup_teams: dict[int, set[int]] = defaultdict(set)
    for fid, tid in (await session.execute(lineup_stmt)).all():
        lineup_teams[fid].add(tid)

    year_of = {r.fixture.id: r.year for r in (*past, *targets)}
    years = {year_of[fid] - 1 for fid in absent}
    importance = await _importance(session, years)

    def team_absences(fixture_id: int, team_id: int) -> TeamAbsences | None:
        if fixture_id not in absent:
            return None  # aucune information d'absence : inconnu, pas « zéro absent »
        players = absent[fixture_id].get(team_id, [])
        w = weighted_absences(year_of[fixture_id], players, importance)
        return TeamAbsences(
            missing=float(sum(1 for _, k in players if k == MISSING)),
            questionable=float(sum(1 for _, k in players if k == QUESTIONABLE)),
            weighted_gk=w["abs_gk"],
            weighted_def=w["abs_def"],
            weighted_mid=w["abs_mid"],
            weighted_att=w["abs_att"],
            weighted_ga=w["abs_ga"],
        )

    history = [
        HistoricalMatch(
            match_id=r.fixture.id,
            kickoff=r.fixture.kickoff_at,
            competition=r.competition,
            season=season_label(r.year),
            home=r.home,
            away=r.away,
            home_goals=int(r.result.ft_home) if r.result and r.result.ft_home is not None else 0,
            away_goals=int(r.result.ft_away) if r.result and r.result.ft_away is not None else 0,
            home_sot=_sot(shots.get((r.fixture.id, r.fixture.home_team_id))),
            away_sot=_sot(shots.get((r.fixture.id, r.fixture.away_team_id))),
            neutral=r.fixture.is_neutral,
            domestic=r.league,
            home_absences=team_absences(r.fixture.id, r.fixture.home_team_id),
            away_absences=team_absences(r.fixture.id, r.fixture.away_team_id),
        )
        for r in past
    ]
    fixtures = [
        UpcomingFixture(
            match_id=t.fixture.id,
            kickoff=t.fixture.kickoff_at,
            competition=t.competition,
            season=season_label(t.year),
            home=t.home,
            away=t.away,
            neutral=t.fixture.is_neutral,
            domestic=t.league,
            home_absences=team_absences(t.fixture.id, t.fixture.home_team_id),
            away_absences=team_absences(t.fixture.id, t.fixture.away_team_id),
            lineups_known=lineup_teams[t.fixture.id]
            >= {t.fixture.home_team_id, t.fixture.away_team_id},
            home_absences_availability=availability(t.fixture.id, t.fixture.home_team_id),
            away_absences_availability=availability(t.fixture.id, t.fixture.away_team_id),
        )
        for t in targets
    ]
    digest = canonical_hash([asdict(m) for m in history])
    snapshots = {
        t.fixture.id: _snapshot(
            as_of, t, fx, absent.get(t.fixture.id, {}), importance, history, digest, replay
        )
        for t, fx in zip(targets, fixtures, strict=True)
    }
    return FeatureSet(as_of, history, fixtures, digest, snapshots)


def _sot(value: int | None) -> float | None:
    return None if value is None else float(value)


async def _importance(
    session: AsyncSession, years: set[int]
) -> dict[tuple[int, int], PlayerImportance]:
    if not years:
        return {}
    stmt = (
        select(PlayerSeasonStat, Season.year)
        .join(Season, Season.id == PlayerSeasonStat.season_id)
        .join(Competition, Competition.id == Season.competition_id)
        .where(Season.year.in_(years), Competition.kind == "league")
    )
    rows = [
        SeasonStatRow(
            season_year=int(year),
            player_id=s.player_id,
            team_id=s.team_id,
            position=s.position,
            minutes=s.minutes or 0,
            goals=s.goals or 0,
            assists=s.assists or 0,
        )
        for s, year in (await session.execute(stmt)).all()
    ]
    return player_importance(rows)


def _snapshot(
    as_of: datetime,
    target: _Row,
    fixture: UpcomingFixture,
    players_by_team: dict[int, list[tuple[int, str]]],
    importance: dict[tuple[int, int], PlayerImportance],
    history: list[HistoricalMatch],
    digest: str,
    replay: bool,
) -> dict[str, Any]:
    """Variables d'un pronostic, telles qu'elles seront figées dans `feature_snapshots`."""

    def side(team_id: int, absences: TeamAbsences | None) -> dict[str, Any]:
        detail = []
        for pid, kind in sorted(players_by_team.get(team_id, [])):
            imp = importance.get((target.year - 1, pid))
            detail.append(
                {
                    "player_id": pid,
                    "type": kind,
                    "position_group": imp.position_group if imp else None,
                    "min_share": imp.min_share if imp else None,
                    "ga_share": imp.ga_share if imp else None,
                }
            )
        return {
            "summary": None if absences is None else asdict(absences),
            "players": detail,
            "availability": fixture.home_absences_availability
            if team_id == target.fixture.home_team_id
            else fixture.away_absences_availability,
        }

    return {
        "version": SNAPSHOT_VERSION,
        "as_of": as_of.isoformat(),
        "fixture": {
            "id": fixture.match_id,
            "kickoff": fixture.kickoff.isoformat(),
            "competition": fixture.competition,
            "season": fixture.season,
            "home": fixture.home,
            "away": fixture.away,
            "neutral": fixture.neutral,
            "domestic": fixture.domestic,
        },
        "absences": {
            "home": side(target.fixture.home_team_id, fixture.home_absences),
            "away": side(target.fixture.away_team_id, fixture.away_absences),
        },
        "replay": replay,
        "lineups_known": fixture.lineups_known,
        "history": {
            "matches": len(history),
            "first_kickoff": history[0].kickoff.isoformat() if history else None,
            "last_kickoff": history[-1].kickoff.isoformat() if history else None,
            "with_shots_on_target": sum(1 for m in history if m.home_sot is not None),
            "digest": digest,
        },
    }


@dataclass(frozen=True)
class StoredSnapshot:
    id: int
    features_hash: str


async def save_snapshot(
    session: AsyncSession, fixture_id: int, as_of: datetime, payload: dict[str, Any]
) -> StoredSnapshot:
    """Fige les variables d'un pronostic. Idempotent : même contenu = même ligne."""
    digest = canonical_hash(payload)
    stmt = (
        insert(FeatureSnapshot)
        .values(fixture_id=fixture_id, as_of=as_utc(as_of), features=payload, features_hash=digest)
        .on_conflict_do_nothing(constraint="uq_feature_snapshot")
    )
    await session.execute(stmt)
    row = (
        await session.execute(
            select(FeatureSnapshot.id).where(
                FeatureSnapshot.fixture_id == fixture_id,
                FeatureSnapshot.as_of == as_utc(as_of),
                FeatureSnapshot.features_hash == digest,
            )
        )
    ).scalar_one()
    return StoredSnapshot(row, digest)
